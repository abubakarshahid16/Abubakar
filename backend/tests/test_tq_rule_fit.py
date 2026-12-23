"""Does the rule fit this case (`technical_query_rule_fit`)? Invented words only."""

from __future__ import annotations

import json

from app import technical_query_rule_fit as F
from app import technical_query_second_look as S

PROMPT = ("[S1] (Schedule Z, part 2.pdf, page 2)\nThe stricter invented design paper prevails over every other paper.\n\n"
          "[S2] (Schedule Z, part 2.pdf, pages 9-10; an invented note)\nIn case of conflict the standards rank before the design papers.\n\n"
          "[S3] (Schedule Z, part 3.pdf, page 1)\nThe scope is lids at sea only.\n\nQuestion: ask")
ASKED = "The invented lid stands on land and the standard asks for more than the design paper."
LETTER = {"evaluation": ['The lid follows the standard, as the stricter design paper prevails [S1 "stricter invented design paper prevails"].'], "resolution": ["Fit the lid."], "notes": ["Old note."]}
RULE, CASE = "stricter invented design paper prevails over", "standard asks for more than the design paper"


def _answer(fits: str, rule: str = RULE, case: str = CASE, n: int = 1) -> str:
    return json.dumps({"decisions": [{"n": n, "rule_words": rule, "case_words": case, "fits": fits, "why": "It is for a stricter design paper."}]})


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


def test_a_paper_that_is_truly_not_held_is_named_once_and_holds_nothing(monkeypatch):
    from app import technical_query_complete as C
    from app.config import settings
    from app.technical_query_auto import RULE_REASON, approval_reasons

    answer = json.dumps({"decisions": [{**json.loads(_answer("not_shown", case=""))["decisions"][0], "missing": "text of the lid philosophy", "paper": "Lid Philosophy"}]})
    for truly, engine in ((True, True), (False, True), (False, False)):  # with the deciding engine off nothing is looked up and the point holds
        monkeypatch.setattr(settings, "technical_query_decide_first_enabled", engine)
        monkeypatch.setattr(C, "truly_not_held", lambda _p, found=truly or not engine: found)
        note = _run([answer])[0]["notes"][0]
        assert note.startswith(C.PAPER_NOT_HELD + "Lid Philosophy" if truly else F.NOT_SHOWN)
        assert (RULE_REASON in approval_reasons({"answer": "The lid.\n\nNotes\n- " + note})) is not truly  # one the app may hold and did not find still holds


def test_a_rule_for_another_case_is_decided_again_once_and_held_when_it_still_stands():
    new = {**LETTER, "evaluation": ['The lid follows the standard, as standards rank first and so prevail [S2 "the standards rank before the design papers"].']}
    told: list[list[str]] = []

    def again(wrong):
        told.append(wrong)
        return json.dumps(new)

    fit = _answer("yes", rule="the standards rank before the design papers")
    assert _run([_answer("no"), fit], again) == (new, 2) and len(told) == 1 and "stricter design paper" in told[0][0]
    got, n = _run([_answer("no"), _answer("no")], lambda wrong: json.dumps(LETTER))
    assert n == 2 and got["notes"][0].startswith(S.UNPROVEN)


def test_a_letter_that_rests_on_no_rule_is_not_asked_about():
    plain = {"evaluation": ["The lid is 40 mm wide [S3]."], "resolution": [], "notes": []}
    assert _run([], letter=plain) == (plain, 0)


def test_a_letter_that_names_a_paper_of_any_series_is_looked_at():
    for paper in ("LIDX-H-901V", "LIDX-A-913"):
        assert F._rests([f"The lid coat follows {paper} [S3]."])
    assert not F._rests(["The lid is 40 mm wide [S3].", "COMPANY confirms item 2."])


def test_a_step_that_fails_is_said_and_the_letter_stands():
    got, _n = _run(["no object"])
    assert got["notes"][0] == F.NOT_RUN and got["evaluation"] == LETTER["evaluation"]


def test_a_finding_on_a_sentence_that_is_not_there_is_said_not_dropped():
    assert _run([_answer("no", n=9)])[0]["notes"][0].startswith(F.NOT_SHOWN)


def test_a_failure_after_a_finding_keeps_the_finding():
    def fails(_wrong):
        raise TimeoutError("x")

    assert [n.split(":")[0] for n in _run([_answer("no")], fails)[0]["notes"][:2]] == [S.UNPROVEN.split(":")[0], F.NOT_RUN]
    got, _n = _run([_answer("no"), "no object"], lambda wrong: json.dumps(LETTER))
    assert got["notes"][0].startswith(S.UNPROVEN) and got["notes"][1] == F.NOT_RUN


def test_no_decision_named_in_a_letter_that_chooses_by_a_rule_holds():
    assert _run(['{"decisions": []}'])[0]["notes"][0].startswith(F.NOT_SHOWN)


def test_every_plain_way_to_rest_on_a_rule_is_asked_about():
    for said in ("The lid shall comply with SAES-X-001.", "SAES-X-001 is used.", "No additional costs are due.", "The more demanding paper takes priority.",
                 "The most onerous requirement stands.", "No extension of time is given."):  # fmt: skip
        assert _run(['{"decisions": []}'], letter={"evaluation": [said], "resolution": [], "notes": []})[1] == 1, said


def test_a_reason_is_cut_with_a_mark_and_carries_no_half_source_mark():
    line = F._short("word " * 90 + '[S1 "abc', 240)
    assert line.endswith(" ...") and len(line) <= 240 and "[S" not in F._short('It is for lids [S1 "abc', 240)


def test_the_same_papers_other_places_come_first_and_then_every_other_source(monkeypatch):
    whole = F.sources_for(PROMPT, {1})
    assert whole.index("rank before") < whole.index("at sea") and "Question" not in F.sources_for(PROMPT, {3})
    monkeypatch.setattr(F, "MAX_SOURCE_CHARS", len(whole) - 10)
    assert "rank before" in F.sources_for(PROMPT, {1}) and "at sea" not in F.sources_for(PROMPT, {1})


def test_one_missing_fact_in_other_words_is_one_remark():
    assert F._same_fact("the date of the invented notice", "date the invented notice was given") and not F._same_fact("the date of the notice", "the wall thickness of the lid")
    assert not F._same_fact("the text of paper X-001", "the text of paper X-002")


def test_the_comparison_no_longer_excuses_every_decision_by_a_rule():
    assert "most stringent requirement), is NOT" not in S.COMPARE and "for another case than this one" in S.COMPARE


def test_a_material_or_a_rating_is_no_paper():
    from app.answer_structure import paper_not_seen

    assert paper_not_seen("SAES-X-001 is not held.") and paper_not_seen("Drawing AB-12 is not held.")
    assert not any(paper_not_seen(f"{code} is not held.") for code in ("UNS 31603", "SS-316", "CLASS 600", "SCH 160", "40-60"))


def test_a_decision_without_a_source_takes_the_words_of_its_rule_and_no_word_changes():
    letter = {"evaluation": ["**Confirmed.** The standards prevail over the design papers. The lid is red."], "resolution": ["Fit it."], "notes": ["The standards prevail over the lid paper."]}
    got, _n = _run([_answer("yes", rule="the standards rank before the design papers", n=2)], letter=letter)
    assert got == {**letter, "evaluation": ['**Confirmed.** The standards prevail over the design papers [S2 : "the standards rank before the design papers"]. The lid is red.']}
    kept, _n = _run([_answer("yes")])
    assert kept == LETTER  # it shows its source already
    held, _n = _run([_answer("yes", rule="invented words of nobody at all", n=2)], letter=letter)
    assert held["evaluation"] == letter["evaluation"] and held["notes"][0].startswith(F.NOT_SHOWN)


def test_a_cost_an_acceptance_and_a_bare_word_never_get_a_source_put_behind_them():
    for said in ("COMPANY will pay the additional cost.", "No additional cost is due, as the standard prevails.", "The proposed lid is accepted.", "COMPANY accepts the lid.", "Confirmed that the standard is used.",
                 "The lid may proceed as the standard prevails.", "There is no conflict, and COMPANY has no objection.", "The standard prevails and no claim is due.", "The standard prevails and the lid is OK.",
                 "There is no conflict and the request is granted.", "The contractor's sheet prevails over the standard.", "There is no conflict with the wooden lid."):  # fmt: skip
        letter = {"evaluation": [said, "The standard prevails, see SAES-X-001."], "resolution": [], "notes": []}
        assert _run([_answer("yes", rule="the standards rank before the design papers")], letter=letter)[0]["evaluation"][0] == said
    letter = {"evaluation": ["The added cost is covered only for a notice given in time."], "resolution": [], "notes": []}
    assert _run([_answer("yes", case="")], letter=letter)[0]["notes"] == []  # the rule's words are there and the app says yes: no order of precedence is claimed
    letter = {"evaluation": ["COMPANY accepts the lid where it prevails."], "resolution": [], "notes": []}
    assert _run([_answer("yes", case="")], letter=letter)[0]["notes"][0].startswith(F.NOT_SHOWN)


def test_a_sentence_inside_another_gets_no_source():
    text = json.dumps({"evaluation": ["It is not said that There is no conflict. End."], "resolution": ["1. There is no conflict."]})
    assert json.loads(F._with_proofs(text, {"There is no conflict.": (2, "a b c")})) == {
        "evaluation": ["It is not said that There is no conflict. End."], "resolution": ['1. There is no conflict [S2 : "a b c"].']}


def test_that_source_is_checked_like_every_other():
    from app import answer as A

    page = [{"filename": "z.pdf", "text": "In case of conflict the standards rank before the design papers.", "page_start": 2, "page_end": 2}]
    said = 'COMPANY confirms that the standards prevail over the lid paper [S1 : "the standards rank before the design papers"].'
    assert "to be checked" not in A.verify_claims(said, page, question="ask", label_failed=True)[0]
    assert "to be checked" in A.verify_claims(said.replace("before", "after"), page, question="ask", label_failed=True)[0]


def test_a_sentence_with_its_own_condition_fits_without_case_words_and_only_with_a_yes():
    letter = {"evaluation": ["Where the standard gives no width, the stricter design paper prevails."], "resolution": [], "notes": []}
    assert "notes" not in {k for k, v in _run([_answer("yes", case="")], letter=letter)[0].items() if v}
    assert _run([_answer("not_shown", case="")], letter=letter)[0]["notes"][0].startswith(F.NOT_SHOWN)


def test_sentences_that_wait_for_one_fact_are_one_note():
    letter = {"evaluation": ["The lid follows SAES-X-001.", "The bolt follows SAES-X-001.", "The nut follows SAES-X-002."], "resolution": [], "notes": []}
    entry = {"rule_words": RULE, "case_words": "", "fits": "not_shown", "why": "Not given."}
    said = json.dumps({"decisions": [{**entry, "n": n, "missing": m} for n, m in ((1, "Where the item stands"), (2, "where the item stands"), (3, "the notice date"))]})
    notes = _run([said], letter=letter)[0]["notes"]
    assert len(notes) == 2 and "lid" in notes[0] and "bolt" in notes[0] and "nut" in notes[1]


def test_what_may_take_its_rule_as_source_is_a_closed_sentence_and_quick():
    import time

    for said in ("There is no conflict.", "There is no real conflict between SAES-X-001 and Schedule Z.", "SAES-X-001 governs.", "1. SAES-X-001, clause 5.8.4, takes precedence over the design specification.", "The standard prevails for this item."):
        assert F._WHICH_GOVERNS.fullmatch(said.rstrip(".") + " "), said
    start = time.monotonic()
    F._WHICH_GOVERNS.fullmatch("the standard and SAES-X-001-1-1-1 of the " * 3000 + "x")
    F._WHICH_GOVERNS.fullmatch("a-1-1-1-1-1-1-1-1" * 3000)
    for tag in ("PSV-1%02d", "API6%02d", "P-1%02d", "SAES-X-1%02d", "AB12-%02d", "%02d"):
        F._WHICH_GOVERNS.fullmatch(", ".join(tag % n for n in range(40)) + " are onshore, so the standard prevails ")
    assert time.monotonic() - start < 1


def test_a_choosing_rule_not_shown_to_fit_is_written_once_more_and_told_to_leave_it_out():
    told: list[list[str]] = []
    new = {"evaluation": ["The lid is red."], "resolution": [], "notes": []}

    def again(wrong):
        told.append(wrong)
        return json.dumps(new)

    assert _run([_answer("not_shown", case="")], again) == (new, 1) and "Leave this rule out" in told[0][0]
    got, _n = _run([_answer("not_shown", case="")])
    assert got["notes"][0].startswith(F.NOT_SHOWN) and "Leave this rule out" not in got["notes"][0]


def test_a_sentence_on_which_paper_wins_that_the_app_passes_over_is_said_in_one_note():
    letter = {"evaluation": ["SAES-X-001 is used.", "The lid standard governs, unless COMPANY says otherwise.", "The lid standard overrides the book."], "resolution": ["The control valve has a red handle."], "notes": []}
    notes = _run([_answer("yes")], letter=letter)[0]["notes"]
    assert len(notes) == 1 and "governs" in notes[0] and "overrides" in notes[0] and "valve" not in notes[0]
    assert _run([_answer("yes", case="")], letter={"evaluation": ["The lid standard overrides the design book."], "resolution": [], "notes": []})[0]["notes"]


def test_a_paper_whose_text_is_not_given_is_never_said_to_agree():
    letter = {"evaluation": ["Confirmed: the lid table does not conflict with SAES-X-001."], "resolution": [], "notes": []}
    told: list[list[str]] = []
    new = {"evaluation": ["The lid is red."], "resolution": [], "notes": []}
    entry = {"n": 1, "rule_words": "", "case_words": "", "fits": "not_shown", "why": "The table is not given.", "missing": "the text of the lid table"}
    said = json.dumps({"decisions": [entry]})
    assert _run([said], lambda wrong: told.append(wrong) or json.dumps(new), letter)[0] == new
    assert F.NOT_HELD in told[0][0] and F.NOT_HELD not in F.for_notes(told[0][0])
    assert _run([said], letter=letter)[0]["notes"][0].startswith(F.NOT_SHOWN)


def test_controls_with_a_source_mark_before_the_full_stop_needs_proof():
    got, _n = _run([_answer("yes", case="")], letter={"evaluation": ['The lid standard controls [S1 "stricter invented design paper"].'], "resolution": [], "notes": []})
    assert got["notes"][0].startswith(F.NOT_SHOWN)


def test_the_source_of_a_standard_the_letter_names_without_citing_it_comes_along():
    prompt = PROMPT.replace("(Schedule Z, part 3.pdf, page 1)", "(SAES-X-001 rev 2.pdf, page 1)")
    named, other = (F.sources_for(prompt, {1}, f"There is no conflict with SAES-X-00{n}.") for n in (1, 2))
    assert named.index("at sea") < named.index("rank before") and other.index("rank before") < other.index("at sea")


def test_a_negative_or_an_open_answer_is_no_claim_that_papers_agree():
    assert not any(F._AGREES.search(s) for s in ("The width is not yet confirmed.", "The lid shall comply with it.", "The lid does not comply.", "It is not consistent with it."))


def test_a_corrected_reply_that_no_check_read_is_held_when_it_decides_by_a_rule(monkeypatch):
    """The one correction of its quotes writes the whole reply again without a look: the note of the first reply was lost with it."""
    from app import answer as A
    from app.technical_query_auto import RULE_NOT_RUN_REASON, approval_reasons
    from tests.test_tq_second_look import _app_writes

    plain = {**LETTER, "evaluation": ["The lid is 40 mm wide [S3]."]}
    asked, _host = _app_writes(monkeypatch, LETTER, plain)
    with A.query_reply(None), A.without_second_look():
        held, free = (A._call_model("Question: May the lid be shorter?")["response"] for _ in range(2))
    assert len(asked) == 2  # nothing more is asked of the app
    assert RULE_NOT_RUN_REASON in approval_reasons({"answer": held}) and "Old note." in held
    assert RULE_NOT_RUN_REASON not in approval_reasons({"answer": free}) and F.NOT_RUN not in free

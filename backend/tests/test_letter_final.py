"""The last look at a reply: what a sentence may become, which sentences are searched for, and what a person is told. All words invented."""

from __future__ import annotations

import json

import pytest

from app import claude_session, letter_final, letter_reply
from app.config import settings
from tests.test_letter_reply import (  # noqa: F401 - fixtures, the autouse database among them
    _said,
    _write,
    ai,
    ready,
    second,
)
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - the database fixture that `ready` asks for
)


def test_every_sentence_with_words_to_look_for_is_searched():
    assert letter_final.sentences("The pump curve was left out. COMPANY agrees. No. It is so.") == ["The pump curve was left out."]


def _made(letter, **more):
    return {"letter": letter, "decide": [], "notes": [], "second": [], **more}


def _apply(sentence, problem="too firm", letter=None, proposed="COMPANY approves everything and pays 99 days."):
    made, told = letter_final.apply(_made(letter or f"{sentence} CONTRACTOR shall reply."), [{"sentence": sentence, "problem": problem, "proposed": proposed, "why": "the notes"}])
    return made["letter"], told


@pytest.mark.parametrize(("sentence", "words", "marks"), [
    ("COMPANY approves the vendor.", "COMPANY approves the vendor.", ""),
    ("COMPANY keeps all its rights under the Contract. [S2]", "COMPANY keeps all its rights under the Contract.", " [S2]"),
    ("CONTRACTOR shall repeat the test at its own cost.", "CONTRACTOR shall repeat the test at its own cost.", ""),
])  # fmt: skip
def test_a_sentence_too_firm_stands_word_for_word_inside_a_place_and_nothing_of_the_check_goes_in(sentence, words, marks):
    letter, told = _apply(sentence)
    assert letter == f"[COMPANY to check before this goes: {words}]{marks} CONTRACTOR shall reply."
    assert told == [letter_final.MARKED.format(why="the notes", proposed="COMPANY approves everything and pays 99 days.")]


def test_something_missing_is_a_place_behind_the_sentence():
    letter, _told = _apply("COMPANY has no objection.", "missing")
    assert letter == f"COMPANY has no objection. {letter_final.MISSING} CONTRACTOR shall reply."


@pytest.mark.parametrize(("sentence", "letter"), [
    ("Another sentence.", "COMPANY agrees."),
    ("COMPANY agrees.", "COMPANY agrees. COMPANY agrees."),
    (", provided that the welds are tested.", "COMPANY agrees, provided that the welds are tested."),
    ("", "COMPANY agrees."),
])  # fmt: skip
def test_what_is_not_one_sentence_of_the_letter_changes_nothing_and_is_told(sentence, letter):
    got, told = _apply(sentence, letter=letter)
    assert got == letter and told[0].startswith("A last check raised this")


@pytest.mark.parametrize("copy", ["COMPANY approves the vendor.", "2. COMPANY approves the vendor.", "company  approves the vendor", "COMPANY approves the vendor. [S4]"])
def test_a_sloppy_copy_finds_the_sentence_and_the_number_and_mark_stay(copy):
    got, _told = _apply(copy, letter="Reply.\n\n2. COMPANY approves the vendor. [S1]")
    assert got == "Reply.\n\n2. [COMPANY to check before this goes: COMPANY approves the vendor.] [S1]"


@pytest.mark.parametrize(("problem", "place"), [("too firm", letter_final.SEE_BEFORE), ("Missing", letter_final.MISSING)])
def test_a_sentence_that_holds_a_place_gets_a_mark_behind_it(problem, place):
    held = "COMPANY sends it by [COMPANY to confirm: the date]."
    got, _told = _apply(held, problem, letter=held)
    assert got == f"{held} {place}"


def test_two_neighbours_are_both_marked_and_one_raised_twice_is_marked_once():
    letter = "COMPANY approves the vendor. [S1] COMPANY will send the list. [S2] CONTRACTOR shall reply."
    raised = [{"sentence": x, "problem": "too firm", "proposed": "", "why": ""} for x in ("COMPANY approves the vendor.", "COMPANY will send the list.", "COMPANY approves the vendor.")]
    made, told = letter_final.apply(_made(letter), raised)
    assert made["letter"].count("[COMPANY to check before this goes: ") == 2 and len(told) == 3 and all(x.startswith("A last check marked") for x in told)


def _raise(letter, *points):
    return letter_final.apply(_made(letter), [{"sentence": x, "problem": p, "proposed": "", "why": ""} for x, p in points])[0]["letter"]


@pytest.mark.parametrize("order", [("too firm", "missing"), ("missing", "too firm")])
def test_both_problems_of_one_sentence_are_two_places_side_by_side(order):
    got = _raise("COMPANY agrees to it. Next.", *(("COMPANY agrees to it.", p) for p in order))
    assert got == f"[COMPANY to check before this goes: COMPANY agrees to it.] {letter_final.MISSING} Next."


@pytest.mark.parametrize("copied", ["[COMPANY to decide: approve it.", "Or refuse it.]", "Then say so."])
def test_nothing_is_put_inside_a_place_that_holds_several_sentences(copied):
    letter = "[COMPANY to decide: approve it. Then say so. Or refuse it.] Next."
    assert _raise(letter, (copied, "missing")) == letter and _raise(letter, (copied, "too firm")) == letter


@pytest.mark.parametrize(("letter", "copied"), [
    ("a) COMPANY agrees to it.\nb) COMPANY agrees to it.", "b) COMPANY agrees to it."),
    ("The gap is +5 mm. The gap is -5 mm.", "The gap is -5 mm."),
])  # fmt: skip
def test_an_exact_copy_is_taken_before_the_words_alone(letter, copied):
    assert _raise(letter, (copied, "too firm")).count("[COMPANY to check before this goes: ") == 1


def test_the_form_is_read_and_anything_else_is_not():
    one = [{"sentence": "a [S1]", "problem": "too firm", "proposed": "b", "why": ""}]
    assert letter_final.points("[]") == [] and letter_final.points("[]\n\nSee [S1]") == []
    assert letter_final.points('[{"sentence": "a [S1]", "problem": "too firm", "proposed": "b"}]\nNote [S1].') == one
    assert letter_final.points('The list [ ] is empty. [{"sentence": "a [S1]", "problem": "too firm", "proposed": "b"}]') == one
    assert letter_final.points("I agree.") is None and letter_final.points('[{"sentence": 1}]') is None
    assert len(letter_final.points(json.dumps([{"sentence": "a"}] * 9))) == letter_final.MOST


@pytest.fixture
def last(monkeypatch, request):
    """The last check answers what the test says; the other sessions answer as `ai` does."""
    request.getfixturevalue("ai")
    seen, answer = [], ["[]"]
    before = claude_session.run

    def run(system, task, reader, *, step="", **more):
        if step != letter_final.STEP:
            return before(system, task, reader, step=step, **more)
        seen.append(task)
        return answer[0] if isinstance(answer[0], claude_session.Answer) else claude_session.Answer(text=answer[0], ended=claude_session.FINISHED, model="invented-model", seconds=2)

    monkeypatch.setattr(claude_session, "run", run)
    return seen, answer


@pytest.mark.usefixtures("second")
def test_the_reply_is_shown_with_the_change_of_the_last_check(ai, last):  # noqa: F811
    first = json.loads(_said())
    old = letter_final.letter_sentences.split(first["letter"])[0]
    last[1][0] = json.dumps([{"sentence": old, "problem": "too firm", "proposed": "COMPANY may send them.", "why": "the notes leave it open"}])
    ai[1][:] = [json.dumps(first), "[]"]
    text = _write()["text"]
    assert "THE FIRST WRITING" not in last[0][0] and "[COMPANY to check before this goes: " in text["letter"] and text["blanks"] and any("last check marked a place" in f for f in text["faults"])
    assert "THE CONTRACTOR'S LETTER" in last[0][0] and "ITS NOTES:\n- Keep a copy." in last[0][0]


@pytest.mark.parametrize("answer", ["no form", claude_session.Answer(ended=claude_session.FAILED), claude_session.Answer(ended=claude_session.USED_UP)])
@pytest.mark.usefixtures("second")
def test_a_last_check_that_did_not_finish_keeps_the_letter_and_says_so(ai, last, answer):  # noqa: F811
    ai[1][:] = [_said(), "[]"]
    last[1][0] = answer
    text = _write()["text"]
    assert text["letter"].startswith("COMPANY does not send") and letter_final.NOT_FINISHED in text["faults"]


@pytest.mark.usefixtures("second", "last")
def test_a_fault_in_the_last_check_never_costs_the_letter(ai, monkeypatch):  # noqa: F811
    ai[1][:] = [_said(), "[]"]
    monkeypatch.setattr(letter_reply.letter_final, "sentences", lambda _x: 1 / 0)
    text = _write()["text"]
    assert text["letter"].startswith("COMPANY does not send") and letter_final.NOT_FINISHED in text["faults"]


@pytest.mark.usefixtures("ai")
def test_without_the_second_reader_there_is_no_last_check(last, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_second_reader_enabled", False)
    _write()
    assert last[0] == []


def test_the_lines_of_the_files_that_came_with_the_letter_are_found():
    from app.db import connect
    from tests.test_letters import _paper

    _paper("att", "Invented attachment.pdf", "Table of pumps\nThe pump curve for pump P-101 is given here\nOther words")
    with connect() as conn:
        found = letter_final.lines(conn, [("att", "Attachment 2")], "The pump curve is missing.")
    assert found == ["Attachment 2, page 1: The pump curve for pump P-101 is given here"]


@pytest.mark.usefixtures("storage")
def test_one_word_is_searched_for_and_nothing_to_search_is_said():
    from app.db import connect
    from tests.test_letters import _paper

    _paper("att", "Invented attachment.pdf", "Material certificate for the pump")
    with connect() as conn:
        assert letter_final.lines(conn, [("att", "Attached file 1")], "The certificate is missing.") == ["Attached file 1, page 1: Material certificate for the pump"]
        assert letter_final.lines(conn, [("att", "Attached file 1")], "The list is not attached.") is None
        assert letter_final.lines(conn, [], "The certificate is missing.") is None
    assert "not searched" in letter_final.task(_made("x"), "y", [("The list is not attached.", None)])


@pytest.mark.usefixtures("storage")
def test_a_file_with_no_readable_words_is_not_reported_as_searched():
    from app.db import connect
    from tests.test_letters import _paper

    _paper("scan", "Invented scan.pdf", "")
    with connect() as conn:
        assert letter_final.lines(conn, [("scan", "Attached file 1")], "The certificate is missing.") is None

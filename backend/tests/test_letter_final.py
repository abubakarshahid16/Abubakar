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

CLAIM = [
    "The pump curve is missing.",
    "The test plan has not been provided.",
    "The layout drawing was not included.",
    "The calibration record is not attached.",
    "The schedule does not include the second pump.",
    "Attachment 2 does not show the valve tag.",
    "No method statement was attached.",
    "No signed copy has been received.",
    "The vendor stands only on the older list.",
    "The data appear only in Attachment 3.",
    "The approved list will be provided with a separate letter.",
    "COMPANY will send the drawing list.",
    "COMPANY will provide the soil report.",
    "A copy of the schedule is attached.",
    "Attached are the requested lists.",
    "The certificate is absent.",
    "The document is not held.",
    "The names are not listed.",
    "The list is enclosed for your use.",
    "The drawings shall be issued next week.",
    "The test plan has not yet been provided.",
    "The plan could not be found.",
    "The curve cannot be found in the attachments.",
    "CONTRACTOR did not attach the curve.",
    "The submission lacks the pump curve.",
    "The attachments contain no pump curve.",
    "The letter came without the pump curve.",
    "The curve is not yet available.",
    "There is no pump curve in the submission.",
    "The test plan was omitted.",
    "CONTRACTOR failed to submit the curve.",
]
NO_CLAIM = [
    "COMPANY does not approve the request.",
    "CONTRACTOR shall submit the test plan before the works begin.",
    "COMPANY has no objection, provided that the welds are tested.",
    "This letter does not approve any order.",
    "CONTRACTOR is not relieved of any duty.",
    "COMPANY keeps all its rights under the Contract.",
    "The request is rejected.",
    "Clause 4.2 applies to this work.",
    "CONTRACTOR shall resubmit by the date set.",
    "COMPANY orders no change.",
]


@pytest.mark.parametrize("sentence", CLAIM)
def test_a_sentence_that_says_missing_only_or_to_be_sent_is_searched_for(sentence):
    assert letter_final.claims(sentence) == [sentence]


@pytest.mark.parametrize("sentence", NO_CLAIM)
def test_other_sentences_are_not_searched_for(sentence):
    assert letter_final.claims(sentence) == []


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
    ("[COMPANY to decide: yes or no].", "[COMPANY to decide: yes or no]."),
])  # fmt: skip
def test_anything_but_one_whole_plain_sentence_changes_nothing_and_is_told(sentence, letter):
    got, told = _apply(sentence, letter=letter)
    assert got == letter and told[0].startswith("A last check raised this")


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
    assert "[COMPANY to check before this goes: " in text["letter"] and text["blanks"] and any("last check marked a place" in f for f in text["faults"])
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
    monkeypatch.setattr(letter_reply.letter_final, "claims", lambda _x: 1 / 0)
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

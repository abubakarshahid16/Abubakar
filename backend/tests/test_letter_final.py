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


def _apply(old, new, letter=None, **more):
    made, told = letter_final.apply(_made(letter or f"{old} CONTRACTOR shall reply.", **more), [{"old": old, "new": new, "why": "the notes"}])
    return made["letter"], told


@pytest.mark.parametrize(("old", "new"), [
    ("COMPANY approves the vendor.", "[COMPANY to decide: approved or not approved]."),
    ("The test plan is missing.", "[COMPANY to check: the test plan may stand in Attached file 2, page 1]."),
    ("2. COMPANY will send the drawing list. [S1]", "2. [COMPANY to check: is there such a list?] [S1]"),
    ("COMPANY has no objection to the plan.", "COMPANY has no objection to the plan. CONTRACTOR shall send the signed record."),
    ("COMPANY has no objection to the plan.", "COMPANY has no objection to the plan. COMPANY keeps all its rights under the Contract."),
    ("COMPANY has noted the request.", "COMPANY has noted the request. CONTRACTOR shall submit the record within 14 days."),
])  # fmt: skip
def test_a_place_for_company_or_an_added_request_goes_in_and_is_told(old, new):
    letter, told = _apply(old, new, notes=["The contract gives 14 days."])
    assert letter.startswith(new) and told == [letter_final.CHANGED.format(old=old, new=new, why="the notes")]


@pytest.mark.parametrize(("old", "new"), [
    ("COMPANY does not approve the vendor.", "COMPANY approves the vendor."),
    ("COMPANY does not approve the vendor.", "COMPANY has no objection to the vendor."),
    ("COMPANY does not approve the vendor.", "COMPANY approves the vendor. [COMPANY to confirm: the address]."),
    ("The claim is rejected.", "COMPANY will pay the claim. [COMPANY to decide: the date]."),
    ("The request is rejected.", "COMPANY has noted the request."),
    ("COMPANY has no objection, provided that the welds are tested.", "COMPANY has no objection."),
    ("CONTRACTOR shall send the plan before the works begin.", "CONTRACTOR shall send the plan."),
    ("COMPANY keeps all its rights under the Contract.", "[COMPANY to decide: which rights]."),
    ("This letter does not approve any order.", "[COMPANY to decide: an order or not]."),
    ("COMPANY has noted the request.", "COMPANY has noted the request. COMPANY will pay for it."),
    ("COMPANY has noted the request.", "COMPANY has noted the request. CONTRACTOR shall send the bill, which COMPANY will pay."),
    ("COMPANY has noted the request.", "COMPANY has noted the request. CONTRACTOR shall submit the record within 21 days."),
    ("COMPANY has noted the request.", "COMPANY has noted the request. CONTRACTOR is to send it. [S9]"),
    ("COMPANY has noted the request.", ""),
])  # fmt: skip
def test_every_other_change_stays_out_and_is_told(old, new):
    letter, told = _apply(old, new)
    assert letter.startswith(old) and told == [letter_final.NOT_PUT_IN.format(old=old, new=new or "to take it out", why="the notes")]


def test_only_a_whole_sentence_that_stands_once_is_changed():
    place = "[COMPANY to decide: x]."
    assert _apply("Another sentence.", place, letter="COMPANY agrees.")[0] == "COMPANY agrees."
    assert _apply("COMPANY agrees.", place, letter="COMPANY agrees. COMPANY agrees.")[0] == "COMPANY agrees. COMPANY agrees."
    assert _apply(", provided that the welds are tested.", place, letter="COMPANY agrees, provided that the welds are tested.")[1][0].startswith("A last check proposed")


def test_the_form_is_read_and_anything_else_is_not():
    assert letter_final.edits("[]") == [] and letter_final.edits('see [S1]: [{"old": "a", "new": "b"}]') == [{"old": "a", "new": "b", "why": ""}]
    assert letter_final.edits('[{"old": "a [S1]", "new": "b"}]\nNote [S1].') == [{"old": "a [S1]", "new": "b", "why": ""}] and letter_final.edits("[]\n\nSee [S1]") == []
    assert letter_final.edits("I agree.") is None and letter_final.edits('[{"old": 1, "new": "b"}]') is None
    assert len(letter_final.edits(json.dumps([{"old": "a", "new": "b"}] * 9))) == letter_final.MOST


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
    last[1][0] = json.dumps([{"old": old, "new": "[COMPANY to decide: sent or not sent].", "why": "the notes leave it open"}])
    ai[1][:] = [json.dumps(first), "[]"]
    text = _write()["text"]
    assert "[COMPANY to decide: sent or not sent]" in text["letter"] and any("last check changed a sentence" in f for f in text["faults"])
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

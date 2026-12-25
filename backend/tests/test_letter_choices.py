"""A point for COMPANY cut for a quick reader: every word of it stays. Invented values only."""

from __future__ import annotations

import re

import pytest

from app import letter_choices

FULL = 'Is the account approved? If yes: the letter says so. If no: the letter refuses it for now. For: the post fits. [S2] Against: no CV came. [S9][S10] Text for no: "not approved for now".'
OLD = 'Is the visit agreed? For: it was asked twice. Text for yes: "agreed, provided that a list comes first". Text for no: "not agreed".'


def test_the_question_then_yes_and_no_and_the_reasons_behind():
    got = letter_choices.cut(FULL)
    assert (got["question"], got["yes"], got["no"]) == ("Is the account approved?", "the letter says so.", "the letter refuses it for now.")
    assert got["more"] == [["For", "the post fits. [S2]"], ["Against", "no CV came. [S9][S10]"], ["Text for no", '"not approved for now".']]


def test_an_older_text_shows_its_exact_words_as_the_lines():
    got = letter_choices.cut(OLD)
    assert got["yes"] == '"agreed, provided that a list comes first".' and got["no"] == '"not agreed".'


@pytest.mark.parametrize("text", [FULL, OLD, "Accept the date?", "COMPANY pays for: tools. For no other reason.", "Which one goes out first? Planning knows. Other way: send both. Words: \"both\".",
                                  "If yes: a. If no: b.", 'The letter asks "may we start now?" Is it refused? If yes: refused. If no: agreed.', 'Agree? Text for yes: "Agreed. If no: reply comes, stop." If no: no.', "Long. " + "The other letter speaks of the same matter and has to change, too. " * 9, "Is it agreed? If yes: " + "word " * 60 + "[S3]. If no: no."])  # fmt: skip
def test_no_word_is_lost(text):
    got = letter_choices.cut(text)
    shown = " ".join([got["question"], got["yes"] or "", got["no"] or "", *(w for part in got["more"] for w in part)])
    assert not set(re.findall(r"[\w\[\]]+", text.lower())) - set(re.findall(r"[\w\[\]]+", shown.lower())) - {"if", "yes", "no", "text", "for"}  # the label of a line that became the yes or the no
    assert got["question"]


def test_the_whole_question_stays_with_its_condition_and_a_label_in_quotes_is_a_word_of_the_letter():
    assert letter_choices.cut("Accept the date? Only when the bond is renewed first. If yes: the letter accepts.")["question"].endswith("renewed first.")
    got = letter_choices.cut('Agree? Text for yes: "Agreed. If no: reply comes, stop." If no: **refused** now.')
    assert (got["yes"], got["no"]) == ('"Agreed. If no: reply comes, stop."', "refused now.")


def test_a_long_line_is_cut_with_a_mark_and_stands_whole_behind():
    got = letter_choices.cut("Is it agreed? If yes: " + "word " * 60 + "end. If no: no.")
    assert got["yes"].endswith("\u2026") and got["more"][0][0] == "If yes" and got["more"][0][1].endswith("end.")


def test_only_a_point_that_the_letter_answers_and_that_is_not_on_money_or_open_stands_lower():
    assert letter_choices.cut("Does the list stay? For: it is short. [S2] Letter stands: yes.")["agree"]
    for text in ("Does the list stay?", "Does the list stay? Letter stands: no.", "Does COMPANY refuse the cost? Letter stands: yes.", "Is the person approved? Letter stands: yes.", "Does the list stay? Read first: letter 9. Letter stands: yes.", "Is it [COMPANY to fill in: place]? Letter stands: yes.", "Does the list stay? Letter stands: yes, once it is looked at.",
                 *(f"Does COMPANY {x}? Letter stands: yes." for x in ("extend the completion", "give more time", "postpone it", "reject the invoice", "keep the retention", "consent to the new manager", "relax the rule", "terminate it", "send 3 people", "see any entitlement", "take the late submission"))):  # fmt: skip
        assert not letter_choices.cut(text)["agree"]

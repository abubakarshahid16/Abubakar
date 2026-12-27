"""A refusal of COMPANY whose source stands in the next sentence (27 Dec 2026): said beside the reply of the direct way, not labelled inside it.
An acceptance, a requirement and a refusal with nothing behind it keep the label that holds approval. Invented texts."""

from __future__ import annotations

import pytest

from app import technical_query_unsupported as US

NO = "COMPANY does not accept a gap of 40 mm."
WHY = "The drawing rule asks for 50 mm [S1]."


def test_a_refusal_with_its_reason_next_is_said_beside_the_reply():
    text, marks = US.label(f"{NO} {WHY}", [], [], found=True)
    assert text == f"{NO} {WHY}" and any("40 mm" in m and "next sentence" in m for m in marks)


def test_other_ways_of_writing_keep_the_label():
    text, _marks = US.label(f"{NO} {WHY}", [], [])
    assert US.POSITION_LABEL in text


@pytest.mark.parametrize("said", [
    f"COMPANY accepts a gap of 40 mm. {WHY}",
    f"COMPANY requires a gap of 60 mm. {WHY}",
    f"COMPANY does not accept 40 mm and accepts 45 mm. {WHY}",
    f"COMPANY does not accept 40 mm and COMPANY requires 60 mm. {WHY}",
    f"{NO} However, the drawing allows 40 mm [S1].",
    f"{NO} For small lines 30 mm is enough [S1].",
    f"{NO} COMPANY accepts 50 mm [S1].",
    f"{NO} The rule asks for more.",
    f"COMPANY does not accept Plan 11 and Plan 53B remains required. {WHY}",
    f"COMPANY does not accept Plan 11; the CONTRACTOR has to provide Plan 53B. {WHY}",
    f"COMPANY does not accept the full claim and grants 5 days. {WHY}",
    f"COMPANY does not accept Plan 11 for small pumps, Plan 11 is acceptable there. {WHY}",
    f"COMPANY does not accept Plan 11 and has no objection to Plan 52. {WHY}",
    f"COMPANY rejects the need for a seal test. {WHY}",
    f"COMPANY does not accept that a seal test is needed. {WHY}",
    f"COMPANY does not accept less than 60 mm. {WHY}",
    f"COMPANY does not accept any delay cost beyond 5 days. {WHY}",
    f"{NO}\n{WHY}",
    NO,
])  # fmt: skip
def test_what_still_holds_approval(said):
    assert US.POSITION_LABEL in US.label(said, [], [], found=True)[0]


def test_the_other_ways_of_writing_stay_as_they_were():
    wrong = "The pump is red [S2]."
    text, _marks = US.label(f"{NO} {WHY} {wrong}", [wrong], [])
    assert US.POSITION_LABEL in text and US.UNSUPPORTED_LABEL in text


@pytest.mark.parametrize("no", ["COMPANY does not accept Plan 11.", "COMPANY cannot accept the 90° connection of the relief valve bypass lines."])
def test_a_plain_refusal(no):
    assert US.label(f"{no} {WHY}", [], [], found=True)[0] == f"{no} {WHY}"

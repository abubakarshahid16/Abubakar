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
    f"{NO}\n{WHY}",
    NO,
])  # fmt: skip
def test_what_still_holds_approval(said):
    assert US.POSITION_LABEL in US.label(said, [], [], found=True)[0]

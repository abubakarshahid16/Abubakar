"""The second writing of a TQ / CFC reply as single changes (`technical_query_changes`, 28 Dec 2026). Invented papers only; no model.

  C1 every word that no change names stays, and a change without a point is not put in;
  C2 all of a point goes in or nothing: an unknown source, words that are not there, a changed reading;
  C3 the whole way: one point, one changed sentence, the engineer is told the place;
  C4 an answer that cannot be read leaves the first letter."""

# ruff: noqa: F811 - `library` is the shared fixture
from __future__ import annotations

import json

import pytest

from app import technical_query_changes as C
from app import technical_query_second_reader as R
from app.config import settings
from tests.test_tq_direct import draft
from tests.test_tq_g_feature_off import storage  # noqa: F401
from tests.test_tq_second_reader import choice, full, held, notes_of, point, sessions
from tests.test_wp009_tq_agent import library  # noqa: F401

LETTER = """Company evaluation
Plan 11 is accepted for the small pump [S1]. The seal is tested at 6 barg [S2].
The invented room has a gas detector [S2].
Resolution / instruction
- Use Plan 11 [S1].
- Test the seal at 6 barg [S2].
Notes for the engineer
- Nothing else was looked for here.
Sources
[{"n": 1, "document_id": "spec", "page": 1, "paper": "INV-1", "clause": "7", "quote": "a b c d"}, {"n": 2, "document_id": "spec", "page": 2, "paper": "INV-1", "clause": "8", "quote": "e f g h"}]"""
FIRST = f"Decisions\n{json.dumps([choice(used=2)])}\n\n{LETTER}"
NEW_SOURCE = {"n": 3, "document_id": "spec", "page": 4, "paper": "INV-1", "clause": "9", "quote": "i j k l"}


def given(*changes, decisions=(), sources=(), kept=()):
    return json.dumps({"changes": list(changes), "decisions": list(decisions), "sources": list(sources), "kept": list(kept)})


def test_c1_only_the_named_words_change():
    out, holds, beside = C.put_in(FIRST, "```json\n" + given(
        {"point": 1, "old": "Plan 11 is accepted for the\nsmall pump [S1].", "new": "Plan 53B is required [S3]."}, {"point": 1, "old": "- Use Plan 11 [S1].", "new": "- Use Plan 53B [S3]."},
        {"point": 2, "after": "- Test the seal at 6 barg [S2].", "new": "- Hand in the test record [S2]."}, {"point": 9, "old": "The invented room has a gas detector [S2].", "new": ""},
        decisions=[{"point": 1, **choice(used=1)}], sources=[NEW_SOURCE], kept=[{"point": 3, "why": "clause 8 on page 2 covers it"}]) + "\n```", ["one", "two", "three", "four"])  # fmt: skip
    decisions, letter = R.split(out)
    want = LETTER.replace("Plan 11 is accepted for the small pump [S1].", "Plan 53B is required [S3].").replace("- Use Plan 11 [S1].", "- Use Plan 53B [S3].")
    want = want.replace("- Test the seal at 6 barg [S2].", "- Test the seal at 6 barg [S2].\n- Hand in the test record [S2].")
    assert letter.strip().split("Sources")[0] == want.split("Sources")[0] and decisions == [choice(used=1)] and '"n": 3' in letter
    assert holds[0] == C.UNANSWERED + "four" and "3 place(s)" in holds[1] and "Hand in the test record" in holds[1] and len(beside) == 1 and "clause 8 on page 2" in beside[0]


def test_c1_a_sentence_taken_out_leaves_nothing_behind():
    out = C.put_in(FIRST, given({"point": 1, "old": "- Use Plan 11 [S1].", "new": ""}, {"point": 1, "old": "The seal is tested at 6 barg [S2].", "new": ""}), ["one"])
    body = R.split(out[0])[1]
    assert "Resolution / instruction\n- Test the seal" in body and "small pump [S1].\nThe invented room" in body and "taken out" in out[1][0]


@pytest.mark.parametrize("bad", [{"old": "Words that nobody wrote there.", "new": "x"}, {"old": "The invented room has a gas detector [S2].", "new": "No detector is needed [S7]."},
                                 {"old": "6 barg [S2].", "new": "x"}, {"new": "x"}, {"old": "The invented room has a gas detector [S2].", "new": "Sources\nx"}])  # fmt: skip
def test_c2_half_a_point_never_goes_in(bad):
    out, holds, _beside = C.put_in(FIRST, given({"point": 1, "old": "- Use Plan 11 [S1].", "new": "- Use Plan 53B [S1]."}, {"point": 1, **bad}), ["one"])
    assert R.split(out)[1].split("Sources")[0].strip() == LETTER.split("Sources")[0].strip() and holds == [C.UNPLACED + "one"]


def test_c2_a_changed_reading_is_not_taken():
    other = choice(used=1, readings=[{"says": "Plan 53B for some pumps", "asks": "more"}, {"says": "Plan 11 for small pumps", "asks": "less"}])
    out, holds, _beside = C.put_in(FIRST, given({"point": 1, "old": "- Use Plan 11 [S1].", "new": "- Use Plan 53B [S1]."}, decisions=[{"point": 1, **other}]), ["one"])
    assert R.split(out)[0] == [choice(used=2)] and holds == [C.UNPLACED + "one"]


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "technical_query_second_reader_enabled", True)
    monkeypatch.setattr(settings, "technical_query_changes_only_enabled", True)


def test_c3_the_whole_way(library, on):
    first = full(choice(used=2))
    line = next(x for x in first.split("\n") if "Plan 53B is required" in x)
    old = line[line.index("Plan 53B is required"):].split("]")[0] + "]"
    run = sessions(first, json.dumps([point()]), given({"point": 1, "after": old, "new": "Plan 53B also covers the small pump [S1]."}, decisions=[{"point": 1, **choice()}]))
    made = draft(*library, run)
    text = made["result"]["answer"]
    assert "The numbered points below are open" in run.seen[2]["task"] and "\n1. " in run.seen[2]["task"]
    assert "Plan 53B is required" in text and "also covers the small pump" in text and held(made)
    assert any("place(s) of the letter were changed" in x for x in notes_of(made)) and R.REWRITTEN not in text


@pytest.mark.parametrize("again", [None, "no change at all", '{"changes": 1}'])
def test_c4_an_answer_nobody_can_read_leaves_the_first_letter(library, on, again):
    made = draft(*library, sessions(full(choice()), json.dumps([point()]), again))
    assert "Plan 53B is required" in made["result"]["answer"] and any("is not used" in x for x in notes_of(made)) and held(made)


def test_c5_an_unsafe_point_answered_only_in_the_notes_holds():
    unsafe = f"The seal {R._EFFECT['unsafe']}: a higher test is needed."
    noted = {"point": 1, "after": "- Nothing else was looked for here.", "new": "- Decide first: a test at 9 barg [S2]?"}
    told = {"point": 1, "old": "- Test the seal at 6 barg [S2].", "new": "- Test the seal at 9 barg [S2]."}
    alone, both, plain = (C.put_in(FIRST, given(*some), [p])[1] for some, p in (([noted], unsafe), ([noted, told], unsafe), ([noted], "one")))
    assert alone[0].startswith(C.ONLY_NOTED) and not any(C.ONLY_NOTED in x for x in [*both, *plain])


THREE = LETTER.replace("- Use Plan 11 [S1].", "    - Plan 11 for pump A [S1]. Plan 32 for pump B [S1]. Paint both pumps in blue [S2].")


@pytest.mark.parametrize(("out", "line"), [((0,), "    - Plan 32 for pump B [S1]. Paint both pumps in blue [S2]."), ((0, 1), "    - Paint both pumps in blue [S2]."), ((2,), "    - Plan 11 for pump A [S1]. Plan 32 for pump B [S1]."), ((0, 1, 2), None)])
def test_c6_sentences_taken_out_of_one_line_leave_the_others_whole(out, line):
    said = ["Plan 11 for pump A [S1].", "Plan 32 for pump B [S1].", "Paint both pumps in blue [S2]."]
    text = C.put_in(THREE, given(*({"point": 1, "old": said[n], "new": ""} for n in out)), ["one"])[0]
    assert "\n- Test the seal at 6 barg [S2].\n" in text and (line is None or f"\n{line}\n" in text) and ("pump" in text.split("Resolution")[1].split("Notes")[0]) is (line is not None)


def test_c6_a_change_and_a_sentence_taken_out_in_one_line():
    text = C.put_in(THREE, given({"point": 1, "old": "Plan 11 for pump A [S1].", "new": "Plan 53B for pump A [S1]."}, {"point": 1, "old": "Paint both pumps in blue [S2].", "new": ""}), ["one"])[0]
    assert "\n    - Plan 53B for pump A [S1]. Plan 32 for pump B [S1].\n" in text


@pytest.mark.parametrize("old", ["Resolution / instruction - Use Plan 11 [S1].", "Notes for the engineer - Nothing else was looked for here."])
def test_c7_a_heading_is_never_taken_away(old):
    text, holds, _ = C.put_in(FIRST, given({"point": 1, "old": old, "new": "Plan 53B is used [S1]."}), ["one"])
    assert LETTER.split("Sources")[0] in text and holds[0].startswith(C.UNPLACED)


def test_c8_the_mark_of_a_decision_on_cost_stays():
    first = f"Decisions\n{json.dumps([choice(used=2, cost_or_time='yes')])}\n\n{LETTER}"
    text = C.put_in(first, given({"point": 1, "old": "- Use Plan 11 [S1].", "new": "- Use Plan 53B [S1]."}, decisions=[{"point": 1, **choice(used=1)}]), ["one"])[0]
    assert R.settles_cost(R.split(text)[0]) and R.split(text)[0][0]["used"] == 1

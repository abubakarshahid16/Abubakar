# ruff: noqa: F811 - the fixtures are imported by name and taken as arguments
"""THE SHAPE OF ONE COMMENT (owner, 17 Dec 2026: one issue per comment, short, the action clear; `aim_review.comment_style`).

The writer, the checking engineer, the item sweep and the page pass are asked for ONE issue per comment: "finding" (one sentence,
at most 30 words), optional "evidence" (at most 25 words), "action" (one imperative sentence, at most 20 words). Code lays the three
out one per line and never cuts, rewrites or drops the AI's words; a comment that breaks the shape is only LABELLED in the team
note. Fake model, invented papers and words only; no paid call, no socket."""

from __future__ import annotations

import json

from app.aim_review import comment_style as CS
from app.aim_review import focused as FOC
from app.aim_review import focused_prompts as FP
from app.aim_review import page_pass as PP
from app.aim_review.prompts import ANSWER_KEYS, parse_json
from tests.test_aim_focused_review import (
    Q_MATERIAL,
    Q_PRESSURE,
    Q_TEMP,
    _ai,
    _c,
    _calls,
    _run,
    _scripted,
    aim_db,  # noqa: F401 - fixture
    focused,  # noqa: F401 - fixture
)

NO_CHALLENGE = {"add": [], "challenge": []}

# ------------------------------------------------------------------ the prompt and its schema


def test_every_comment_shape_asks_one_issue_with_finding_evidence_and_action():
    for shape in (FP.COMMENT_SHAPE, FP.shape()):
        assert '"finding": "<ONE issue in ONE sentence of at most 30 words' in shape
        assert '"evidence": "<optional, at most 25 words' in shape
        assert '"action": "<ONE imperative sentence of at most 20 words' in shape
        assert "two issues are two\ncomments, each with its own page and quote" in shape
        assert "No lists in brackets: name at most 3 items" in shape
    # the bar line still rides the shape when the bar is on (its anchor moved with the finding line)
    assert FP._SHAPE_ANCHOR in FP.COMMENT_SHAPE


def test_the_writer_checker_and_page_pass_all_carry_the_shape(aim_db, focused):
    _r, model = _run(aim_db)
    (w,) = _calls(model, FOC.STEP_WRITE)
    (chk,) = _calls(model, FOC.STEP_CHECK)
    for call in (w, chk):
        assert (
            "HOW A COMMENT IS WRITTEN" in call["prompt"]
            and '"evidence"' in call["prompt"]
        )
    assert '(name at most 3 of them, then "see page N")' in w["prompt"]
    assert (
        "%(shape)s" in PP.PAGE_TASK and "%(shape)s" in FP.SWEEP_TASK
    )  # both are filled from `FP.shape()`


def test_the_resolution_may_give_a_merged_comment_in_the_same_shape():
    task = FP.resolve_task([])
    assert '"evidence": "<optional>", "action": "<optional>"' in task
    assert "ONE issue, one sentence of at most 30 words" in task


# ------------------------------------------------------------------ an app-style answer (REVIEW.md: through parse_json)


def test_an_app_style_answer_with_the_new_shape_is_read_whole():
    answer = {"comments": [
        _c("should fix", "The revision date on the cover differs from the revision block.", 1, Q_PRESSURE,
           evidence="Cover gives one date; the revision block gives another.", action="Correct the cover date."),
        _c("clarification", "The signature fields of the approval block are blank.", 2, Q_MATERIAL,
           action="Sign the approval block before issue."),
    ]}  # fmt: skip
    text = (
        "Here is my review.\n```json\n"
        + json.dumps(answer)
        + "\n```\nThese are all the comments I would raise."
    )
    out = parse_json(text, ANSWER_KEYS[FOC.STEP_WRITE])
    got, bad = FOC._comments(out, "W", 0, "comments")
    assert bad == 0 and [c["id"] for c in got] == ["W001", "W002"]
    assert (
        got[0]["evidence"] == "Cover gives one date; the revision block gives another."
    )
    assert (
        got[1]["evidence"] == ""
        and got[1]["action"] == "Sign the approval block before issue."
    )


# ------------------------------------------------------------------ code lays out, never rewrites; a broken shape is labelled


def test_compose_puts_finding_evidence_and_action_one_per_line_and_never_repeats_a_part():
    assert CS.compose(
        "The value is wrong.", "Paper 5 bar; rule 10 bar.", "Correct it."
    ) == ("The value is wrong.\nPaper 5 bar; rule 10 bar.\nCorrect it.")
    assert (
        CS.compose("The value is wrong. Correct it.", "", "Correct it.")
        == "The value is wrong. Correct it."
    )
    assert CS.compose("Only a finding.", None, None) == "Only a finding."
    # an older run's comment is one block: one part, read as before
    assert CS.parts("One block of an older run. Revise it.") == [
        "One block of an older run. Revise it."
    ]
    assert CS.parts("A.\n\n B. \nC.") == ["A.", "B.", "C."]


def test_the_label_marks_a_long_comment_or_two_actions_and_nothing_else():
    assert CS.long_note("The value is wrong.\nCorrect it.", "Correct it.") == ""
    assert CS.long_note(" ".join(["word"] * (CS.LONG_WORDS + 1))) == CS.LONG_NOTE
    assert CS.long_note("x", "Correct the date and sign the block.") == CS.LONG_NOTE
    assert (
        CS.long_note("The date is wrong. Correct the date. Complete the sign-off.")
        == CS.LONG_NOTE
    )
    assert CS.action_count("Pressure and temperature are missing.") == 0


def test_a_review_shows_each_part_on_its_own_line_and_labels_a_two_issue_comment_without_cutting_it(
    aim_db, focused
):
    long_finding = (
        "The revision description does not match the revision block and the approval fields are blank and the cut-off date "
        "on the cover differs from the one in the notes, which also contain a sentence that stops part way through the text."
    )
    writer = [
        _c("should fix", "The design pressure is below the rule's minimum.", 1, Q_PRESSURE,
           evidence="Paper states 12 bar gauge; the rule asks for more.", action="Correct the design pressure."),
        _c("should fix", long_finding, 1, Q_TEMP, action="Revise the revision block and complete the approval fields."),
    ]  # fmt: skip
    r, _m = _run(aim_db, _scripted(writer, NO_CHALLENGE))
    by_id = {ln["item_id"]: ln for ln in _ai(r)}
    one, two = by_id["W001"], by_id["W002"]
    assert one["comment"] == (
        "The design pressure is below the rule's minimum.\nPaper states 12 bar gauge; the rule asks for more.\n"
        "Correct the design pressure."
    )
    assert CS.LONG_NOTE not in (one.get("code_note") or "")
    # the long comment: kept whole (every word of the AI), sent as written, only the team note labels it
    assert (
        two["comment"]
        == long_finding
        + "\nRevise the revision block and complete the approval fields."
    )
    assert CS.LONG_NOTE in (two.get("code_note") or "")


def test_an_accepted_merge_takes_the_merged_evidence_and_action():
    c = FOC.comment_of(_c("should fix", "First.", 1, "q", action="Do one."), "W001")
    t = FOC.comment_of(
        _c("should fix", "Second.", 1, "q", evidence="Old.", action="Do two."), "W002"
    )
    FOC._merge(
        c,
        t,
        {
            "comment": "One merged finding.",
            "evidence": "Paper 1; rule 2.",
            "action": "Correct it.",
        },
    )
    assert (t["finding"], t["evidence"], t["action"]) == (
        "One merged finding.",
        "Paper 1; rule 2.",
        "Correct it.",
    )
    t2 = FOC.comment_of(
        _c("should fix", "Third.", 1, "q", evidence="Old.", action="Do three."), "W003"
    )
    FOC._merge(
        FOC.comment_of(_c("should fix", "x", 1, "q"), "W004"),
        t2,
        {"comment": "Merged alone."},
    )
    assert (t2["finding"], t2["evidence"], t2["action"]) == (
        "Merged alone.",
        "",
        "",
    )  # as before: no stale action kept


def test_an_evidence_list_is_plain_joined_text_not_a_python_list():
    text = CS.compose(
        "The rating is wrong.",
        ["page 3 says 150 psi", "page 4 says 300 psi"],
        "Confirm the rating.",
    )
    assert "[" not in text and "'" not in text
    assert text.split("\n") == [
        "The rating is wrong.",
        "page 3 says 150 psi; page 4 says 300 psi",
        "Confirm the rating.",
    ]
    assert CS.compose("A.", None, ["x", "y"]) == "A.\nx; y"


def test_comment_of_reads_list_dict_and_zero_parts_as_plain_text():
    got = FOC.comment_of(
        {
            "finding": "Rating differs.",
            "evidence": ["p3: 150", "p4: 300"],
            "action": {"paper": "150 psi", "rule": 0},
        },
        "c1",
    )
    assert got["evidence"] == "p3: 150; p4: 300"
    assert got["action"] == "paper: 150 psi; rule: 0"
    assert "[" not in got["evidence"] + got["action"] and "{" not in got["action"]
    assert FOC.comment_of({"finding": "X.", "evidence": 0}, "c2")["evidence"] == "0"
    assert FOC.comment_of({"finding": "X.", "evidence": None}, "c3")["evidence"] == ""

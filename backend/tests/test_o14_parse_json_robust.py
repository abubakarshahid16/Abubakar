"""The Claude-app lane's reader picks the answer with the most content among every object in the reply (invented values only)."""

import json
import time

import pytest

from app.aim_review import host_model
from app.aim_review.prompts import ANSWER_KEYS, parse_json

KEYS = frozenset({"comments", "pages"})
EMPTY = '{"comments": [], "pages": []}'
REAL = json.dumps({"comments": [{"text": "Invented finding", "page": 3}], "pages": [3]})
ASKED = "Reply with JSON only:\n" + EMPTY + "\nTHE PAPER: invented"


def rp(text, keys=KEYS, asked=ASKED):
    return parse_json(text, keys, robust=True, asked=asked)


def test_echoed_empty_example_then_real_unfenced():
    out = rp(f"The shape is {EMPTY}\nMy answer:\n{REAL}\nDone.")
    assert out["comments"] and out["pages"] == [3]


def test_echoed_empty_example_then_real_fenced():
    out = rp(f"Shape:\n```json\n{EMPTY}\n```\nAnswer:\n```json\n{REAL}\n```\nEnd.")
    assert out["comments"]


def test_real_then_empty_echo_keeps_real():
    assert rp(f"```json\n{REAL}\n```\nI repeat the shape {EMPTY}")["comments"]


def test_quoted_rule_in_first_fence_answer_in_second():
    txt = (
        'The rule reads:\n```\n{ "Shall be tested" and { open\n```\nAnswer:\n```json\n'
        + REAL
        + "\n```"
    )
    assert rp(txt)["pages"] == [3]


def test_quoted_object_without_keys_in_first_fence():
    txt = '```\n{"rule": "x"}\n```\n```json\n' + REAL + "\n```"
    assert rp(txt)["comments"]


def test_braces_in_prose():
    assert rp("Clause {3.1} and {not json} apply. " + REAL + " {tail")["comments"]


def test_brace_noise_does_not_hide_fenced_answer():
    txt = "note " + "{x} " * 250 + '\n```json\n{"comments": [{"f": 1}]}\n```'
    assert rp(txt) == {"comments": [{"f": 1}]}


def test_first_wins_no_size_ranking():
    a, b = '{"comments": ["a"]}', '{"comments": ["b", "c", "d"], "pages": [1]}'
    assert rp(a + " then " + b)["comments"] == ["a"]


def test_round2_empty_answer_not_replaced_by_example():
    from app.aim_review import round2

    asked = round2.TASK % {"comments": "{}"}
    ex = round2.TASK.split("JSON only:\n")[1].split("\n\nTHE EARLIER")[0]
    keys = ANSWER_KEYS["aim_round2"]
    assert parse_json('{"checks": []}\n' + ex, keys, robust=True, asked=asked) == {
        "checks": []
    }
    row = '{"checks": [{"n": 1, "status": "open", "page": 4, "quote": "q"}]}'
    assert parse_json(ex + "\n" + row, keys, robust=True, asked=asked) == json.loads(
        row
    )
    assert parse_json(row + "\n" + ex, keys, robust=True, asked=asked) == json.loads(
        row
    )


def test_crs_editor_empty_with_echoed_example_either_order():
    from app.aim_review import crs_editor

    asked = crs_editor.TASK % {"rows": "x"}
    ex = asked.split("only and no other words:\n")[1].split("\nTHE ROWS")[0]
    keys = ANSWER_KEYS["aim_crs_editor"]
    empty = '{"joins": [], "moves": []}'
    for txt in (
        empty + "\n" + ex,
        ex + "\n" + empty,
        "```json\n" + empty + "\n```\n" + ex,
    ):
        assert parse_json(txt, keys, robust=True, asked=asked) == json.loads(empty)


def test_single_plain_answer_unchanged():
    for txt in (REAL, "```json\n" + REAL + "\n```", "Here: " + REAL):
        assert rp(txt) == json.loads(REAL) == parse_json(txt, KEYS)


def test_no_json_and_no_keys_object():
    assert rp("nothing here") is None
    assert rp('{"other": 1}') is None


def test_api_lane_default_unchanged():
    txt = f"{EMPTY} then {REAL}"
    assert parse_json(txt, KEYS) == json.loads(EMPTY)


@pytest.mark.parametrize("step", sorted(ANSWER_KEYS))
def test_every_step_with_app_style_answer(step):
    keys = ANSWER_KEYS[step]
    shape = {k: [] for k in keys}
    real = {k: [{"x": "invented"}] for k in keys}
    txt = f"Here is my answer, with shape {json.dumps(shape)} above.\n```json\n{json.dumps(real)}\n```\nLet me know if more is needed."
    assert rp(txt, keys) == real
    assert host_model.parse_json(txt, keys, robust=True, asked="") == real


def _best_of_3(txt):
    best = 9.0
    for _ in range(3):
        t = time.perf_counter()
        rp(txt)
        best = min(best, time.perf_counter() - t)
    return best


def test_time_spaces():
    assert _best_of_3(" " * 50000 + "x") < 0.5


def test_time_open_braces():
    assert _best_of_3("{" * 20000) < 0.5
    assert _best_of_3('{"comments": "' * 5000) < 0.5

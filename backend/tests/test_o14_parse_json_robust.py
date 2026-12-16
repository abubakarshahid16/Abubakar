"""The Claude-app lane's reader picks the answer with the most content among every object in the reply (invented values only)."""

import json
import time

import pytest

from app.aim_review import host_model
from app.aim_review.prompts import ANSWER_KEYS, parse_json

KEYS = frozenset({"comments", "pages"})
EMPTY = '{"comments": [], "pages": []}'
REAL = json.dumps({"comments": [{"text": "Invented finding", "page": 3}], "pages": [3]})


def rp(text, keys=KEYS):
    return parse_json(text, keys, robust=True)


def _round2():
    from app.aim_review import round2

    ex = round2.TASK.split("JSON only:\n")[1].split("\n\nTHE EARLIER")[0]
    row = '{"checks": [{"n": 1, "status": "open", "page": 4, "quote": "q"}]}'
    return ANSWER_KEYS["aim_round2"], [
        '{"checks": []}\n' + ex,
        ex + "\n" + row,
        row + "\n" + ex,
    ]


def _editor():
    from app.aim_review import crs_editor

    asked = crs_editor.TASK % {"rows": "x"}
    ex = asked.split("only and no other words:\n")[1].split("\nTHE ROWS")[0]
    empty = '{"joins": [], "moves": []}'
    return ANSWER_KEYS["aim_crs_editor"], [empty + "\n" + ex, ex + "\n" + empty]


def _cases():
    out = [
        (KEYS, t)
        for t in (
            REAL,
            "```json\n" + REAL + "\n```",
            "Here: " + REAL,
            f"The shape is {EMPTY}\nMy answer:\n{REAL}\nDone.",
            f"```json\n{REAL}\n```\nI repeat the shape {EMPTY}",
            f"{EMPTY} then {REAL}",
            "Clause {3.1} and {not json} apply. " + REAL + " {tail",
            "note " + "{x} " * 250 + '\n```json\n{"comments": [{"f": 1}]}\n```',
            "nothing here",
            '{"other": 1}',
        )
    ]
    k, ts = _round2()
    out += [(k, t) for t in ts]
    k, ts = _editor()
    out += [(k, t) for t in ts]
    dk = ANSWER_KEYS["aim_derived"]
    out += [
        (dk, t)
        for t in (
            '{"derived": []}',
            '```json\n{"derived": []}\n```',
            'Here:\n```json\n{"derived":[]}\n```\nDone.',
        )
    ]
    out += [
        (KEYS, '{"answer": {"comments": [{"f": 1}]}}'),
        (KEYS, 'Here {"result": {"comments": [{"f": 1}]}}'),
    ]
    return out


@pytest.mark.parametrize("keys,txt", _cases())
def test_robust_equals_plain_whenever_plain_reads(keys, txt):
    old = parse_json(txt, keys)
    if old is not None:
        assert rp(txt, keys) == old


def test_legit_empty_derived_answer_is_read():
    assert rp('{"derived": []}', ANSWER_KEYS["aim_derived"]) == {"derived": []}


def test_outer_wrapped_answer_read_as_on_main():
    assert rp('{"answer": {"comments": [1]}}') == {"comments": [1]}


def test_quoted_rule_in_first_fence_answer_in_second():
    txt = (
        'The rule reads:\n```\n{ "Shall be tested" and { open\n```\nAnswer:\n```json\n'
        + REAL
        + "\n```"
    )
    assert rp(txt)["pages"] == [3]


def test_quoted_object_with_keys_in_first_fence_is_old_behaviour():
    txt = '```\n{"rule": "x"}\n```\n```json\n' + REAL + "\n```"
    assert rp(txt)["comments"]


def test_braces_in_prose():
    assert rp("Clause {3.1} and {not json} apply. " + REAL + " {tail")["comments"]


def test_brace_noise_does_not_hide_fenced_answer():
    txt = "note " + "{x} " * 250 + '\n```json\n{"comments": [{"f": 1}]}\n```'
    assert rp(txt) == {"comments": [{"f": 1}]}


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
    assert host_model.parse_json(txt, keys, robust=True) == real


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

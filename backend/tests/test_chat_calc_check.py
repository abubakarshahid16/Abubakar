"""Goal 6: arithmetic in a chat answer checked by code (`app/chat_calc_check.py`). Invented values only; no network.

The AI writes a ```calc block; code works every item out again exactly and stores agree / differ / not checked in the message's
`visual_checks`, keyed by the hash of the rebuilt block. The AI's words are never changed and an AI-written "check" is ignored."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import answer as answer_mod
from app import chat_calc_check as calc
from app import chat_model, chat_visual_blocks, claude_host
from app.config import settings
from app.main import app
from tests.test_chat import temp_storage, upload  # noqa: F401 - the fixture

pytestmark = pytest.mark.usefixtures("temp_storage")
ROOT = Path(__file__).resolve().parents[2]


def _item(op, inputs, value, unit, assumed=(), label="Invented calc"):
    return {
        "label": label,
        "op": op,
        "inputs": [
            {"name": f"In {n}", "value": v, "unit": u}
            for n, (v, u) in enumerate(inputs, 1)
        ],
        "result": {"value": value, "unit": unit},
        "assumed": list(assumed),
    }


def _one(op, inputs, value, unit, assumed=(), temperature=None):
    item = _item(op, inputs, value, unit, assumed)
    if temperature is not None:
        item["temperature"] = temperature
    spec = calc.parse_calc(json.dumps({"items": [item]}))
    assert spec is not None
    return calc.check_item(spec["items"][0])


def _fence(items, sources=(), **extra) -> str:
    return (
        "```calc\n"
        + json.dumps({"items": items, "sources": list(sources), **extra})
        + "\n```"
    )


# ---------------------------------------------------------------------------------------------------------- agree / differ


def test_one_and_a_half_times_four_design_values_agree_and_the_factor_is_shown_as_assumed():
    items = [
        _item(
            "product",
            [(v, "bar"), (1.5, "")],
            r,
            "bar",
            assumed=["In 2"],
            label=f"Valve Z{n}",
        )
        for n, (v, r) in enumerate(
            ((23.5, 35.25), (14, 21), (1600, 2400), (2100, 3150)), 1
        )
    ]
    text, _counts, checks = chat_visual_blocks.finalize(
        f"Test pressures below.\n{_fence(items, [1])}",
        [{"text": "Design 23.5 14 1600 2100 bar"}],
    )
    (record,) = checks
    assert (
        record["kind"] == "calc"
        and [i["state"] for i in record["calc"]["items"]] == ["agree"] * 4
    )
    assert [i["code_value"] for i in record["calc"]["items"]] == [
        "35.25",
        "21",
        "2400",
        "3150",
    ]
    assert all(i["assumed"] == ["In 2"] for i in record["calc"]["items"])
    assert record["calc"]["counts"] == {
        "total": 4,
        "agree": 4,
        "differ": 0,
        "not_checked": 0,
    }
    assert (
        record["state"] == "found" and 1.5 not in record["checked"] + record["missing"]
    )  # the assumed factor is not looked for
    assert text.startswith("Test pressures below.")


def test_a_wrong_result_differs_and_says_what_code_gets():
    got = _one("product", [(23.5, "bar"), (1.5, "")], 35.0, "bar")
    assert (
        got["state"] == "differ"
        and got["code_value"] == "35.25"
        and got["stated"] == 35.0
        and got["stated_text"] == "35.0"
    )
    assert (
        got["reason"]
        == "calculation does not match: code gets 35.25 bar, the AI wrote 35.0"
    )


def test_rounding_to_the_decimals_or_significant_figures_written_is_a_rounded_match():
    third = _one("ratio", [(1, ""), (3, "")], 0.33, "")
    assert third["state"] == "agree" and third["rounded"] is True  # 0.33 for 1/3
    assert _one("convert", [(10, "bar")], 145.04, "psi")["state"] == "agree"
    assert _one("convert", [(10, "bar")], 145, "psi")["rounded"] is True
    assert (
        _one("product", [(23.5, "bar"), (1.5, "")], 35, "bar")["rounded"] is True
    )  # 35.25 to 0 decimals
    assert (
        _one("convert", [(1, "km")], 1600, "ft")["rounded"] is False
    )  # 3280.8...: 1600 is no rounding of it
    assert (
        _one("convert", [(1, "km")], 3300, "ft")["state"] == "agree"
    )  # 3280.8 to 2 significant figures
    assert (
        _one("product", [(23.5, "bar"), (1.5, "")], 35.0, "bar")["state"] == "differ"
    )  # 1 decimal written: 35.3 or 35.2
    assert (
        _one("ratio", [(4, ""), (10, "")], 0, "")["state"] == "differ"
    )  # one significant figure never counts
    assert (
        _one("sum", [(0.1, "m"), (0.2, "m")], 0.3, "m")["rounded"] is False
    )  # exact, no floating-point drift
    _text, _c, checks = chat_visual_blocks.finalize(
        _fence([_item("ratio", [(1, ""), (3, "")], 0.33, "")]), []
    )
    assert (
        checks[0]["calc"]["rule"] == calc.ROUNDING_RULE
        and "significant figures" in calc.ROUNDING_RULE
    )


def test_a_whole_numbers_trailing_zeros_never_count_toward_the_two_figure_minimum():
    from fractions import Fraction

    for code, stated in (
        (149, 100),
        (1499, 1000),
        (34, 30),
        (25, 20),
        (25, 30),
        (-149, -100),
    ):
        for written in (
            stated,
            str(stated),
        ):  # a number and the same digits as text: one judgement
            assert calc.agrees(Fraction(code), written)[0] is False, (code, written)
    assert (
        calc.agrees(Fraction(1499), 1000.0)[0] is False
    )  # a decimal point: every figure counts, 1499 is not 1000.0
    assert calc.agrees(Fraction(1499), "1000.0")[0] is False
    assert calc.agrees(Fraction("149.6"), 150) == (
        True,
        True,
    )  # 2 figures: 150 is 149.6 rounded
    assert calc.agrees(Fraction("149.6"), "150") == (True, True)
    assert calc.agrees(Fraction("999.96"), 1000.0) == (
        True,
        True,
    )  # 1000.0 is 999.96 rounded to 1 decimal
    assert calc.agrees(Fraction("999.96"), "1000.0") == (True, True)
    assert (
        _one("convert", [(1, "km")], 3300, "ft")["state"] == "agree"
    )  # 2 leading figures still count
    assert (
        _one("difference", [(170, "m"), (21, "m")], 100, "m")["state"] == "differ"
    )  # 149 is not 100
    assert "100 do not count" in calc.ROUNDING_RULE


# ---------------------------------------------------------------------------------------------------------- units


@pytest.mark.parametrize(
    "value, unit, stated, to",
    [
        (10, "bar", 1.0, "MPa"),
        (10, "bar", 1000, "kPa"),
        (10, "bar", 145.04, "psi"),
        (1, "MPa", 145.04, "psi"),
        (100, "psi", 6.895, "bar"),
        (2, "MPa", 2000, "kPa"),
        (1, "mPa", 0.001, "Pa"),
        (1, "Mm", 1000, "km"),
        (1, "in", 25.4, "mm"),
        (10, "ft", 3.048, "m"),
        (36, "m3/h", 10, "l/s"),
        (3600, "kg/h", 1, "kg/s"),
        (1, "MW", 1000, "kW"),
        (2, "lb", 0.907, "kg"),
        (10, "barg", 145.04, "psig"),
        (500, "ms", 0.5, "s"),
        (1, "kpa", 1000, "Pa"),
        (2, "KW", 2000, "W"),
    ],
)
def test_unit_conversions_by_exact_definitions(value, unit, stated, to):
    got = _one("convert", [(value, unit)], stated, to)
    assert got["state"] == "agree", got


def test_temperature_converts_only_as_a_declared_reading_or_difference():
    assert (
        _one("convert", [(10, "°C")], 18, "°F", temperature="difference")["state"]
        == "agree"
    )  # a rise of 10 C
    assert (
        _one("convert", [(10, "°C")], 50, "°F", temperature="reading")["state"]
        == "agree"
    )
    assert (
        _one("convert", [(10, "°C")], 50, "°F", temperature="difference")["state"]
        == "differ"
    )
    assert (
        _one("convert", [(100, "degC")], 212, "degF", temperature="reading")["state"]
        == "agree"
    )
    assert (
        _one("convert", [(0, "C")], 273.15, "K", temperature="reading")["state"]
        == "agree"
    )
    assert (
        _one("convert", [(10, "K")], 18, "R", temperature="difference")["state"]
        == "agree"
    )
    assert (
        _one("convert", [(10, "°C")], 50, "°F", temperature="warm")["state"]
        == "not_checked"
    )  # not a declaration
    assert (
        "temperature" in calc.PROMPT
        and '"reading"' in calc.PROMPT
        and '"difference"' in calc.PROMPT
    )


def test_bar_and_psi_add_after_conversion_and_a_wrong_sum_differs():
    assert _one("sum", [(12, "bar"), (30, "psi")], 14.07, "bar")["state"] == "agree"
    got = _one("sum", [(12, "bar"), (30, "psi")], 42, "bar")
    assert got["state"] == "differ" and "code gets about 14.0684 bar" in got["reason"]


@pytest.mark.parametrize(
    "op, inputs, unit, why",
    [
        ("sum", [(12, "bar"), (30, "kg")], "bar", "measure different things"),
        ("sum", [(12, "barg"), (30, "bara")], "barg", "gauge or absolute"),
        ("convert", [(10, "barg")], "psia", "gauge or absolute"),
        ("sum", [(80, "°C"), (20, "°F")], "°C", "temperatures in different units"),
        ("convert", [(10, "hp")], "kW", "more than one meaning"),
        ("convert", [(1, "mw")], "kW", "more than one meaning"),
        (
            "convert",
            [(1, "MPA")],
            "bar",
            "more than one meaning",
        ),  # MPa or mPa: case matters
        ("convert", [(1, "MM")], "m", "more than one meaning"),  # mm or Mm
        ("convert", [(60, "S")], "min", "no exact conversion"),  # siemens, not seconds
        ("convert", [(2, "T")], "kg", "no exact conversion"),  # tesla, not tonnes
        (
            "convert",
            [(10, "°C")],
            "°F",
            "reading or a temperature difference",
        ),  # not said which
        ("convert", [(5, "widgets")], "kg", "no exact conversion"),
        ("product", [(10, "kW"), (2, "h")], "kWh", "product of two quantities"),
        ("ratio", [(10, "bar"), (0, "bar")], "", "division by zero"),
        ("percent_of", [(5, "mm"), (0, "mm")], "%", "division by zero"),
        ("percent_change", [(0, "m"), (5, "m")], "%", "division by zero"),
        ("sum", [(None, "bar"), (2, "bar")], "bar", "no number"),
        ("difference", [(1, "m"), (2, "m"), (3, "m")], "m", "takes 2 inputs"),
        ("product", [(20, "°C"), (2, "")], "°C", "only converted"),
    ],
)
def test_what_code_cannot_work_out_exactly_is_not_checked_with_the_reason(
    op, inputs, unit, why
):
    got = _one(op, inputs, 1, unit)
    assert got["state"] == "not_checked" and why in got["reason"], got


def test_ratio_percent_and_percent_change():
    assert _one("ratio", [(30, "bar"), (20, "bar")], 1.5, "")["state"] == "agree"
    assert (
        _one("ratio", [(300, "kPa"), (2, "")], 150, "kPa")["state"] == "agree"
    )  # a quantity over a plain number keeps its unit
    assert _one("percent_of", [(5, "mm"), (20, "mm")], 25, "%")["state"] == "agree"
    assert (
        _one("percent_change", [(100, "m3/h"), (110, "m3/h")], 10, "%")["state"]
        == "agree"
    )
    assert _one("product", [(10, "bar"), (110, "%")], 11, "bar")["state"] == "agree"
    assert (
        _one("difference", [(80, "°C"), (20, "°C")], 60, "°C")["state"] == "agree"
    )  # the same unit: no conversion needed


def test_no_result_given_is_not_checked_but_code_value_is_kept():
    got = _one("sum", [(1.25, "m"), (2, "m")], None, "m")
    assert (
        got["state"] == "not_checked"
        and got["code_value"] == "3.25"
        and "no result" in got["reason"]
    )


# ---------------------------------------------------------------------------------------------------------- the block


def test_a_forged_check_is_ignored_and_the_server_record_decides():
    forged = _item("product", [(23.5, "bar"), (1.5, "")], 30, "bar")
    forged["check"] = {"state": "agree"}
    text, _c, checks = chat_visual_blocks.finalize(
        _fence([forged], check={"state": "agree", "items": ["agree"]}), []
    )
    body = re.search(r"```calc\n(.*?)\n```", text, re.S).group(1)
    assert '"check"' not in body
    assert checks[0]["calc"]["items"][0]["state"] == "differ"
    assert checks[0]["hash"] == chat_visual_blocks.block_hash(body)


def test_a_record_is_keyed_by_the_rebuilt_body_so_an_edited_body_matches_none():
    text, _c, checks = chat_visual_blocks.finalize(
        _fence([_item("sum", [(1, "m"), (2.5, "m")], 3.5, "m")]), []
    )
    body = re.search(r"```calc\n(.*?)\n```", text, re.S).group(1)
    assert {c["hash"] for c in checks} == {chat_visual_blocks.block_hash(body)}
    tampered = body.replace("3.5", "4.5")
    assert chat_visual_blocks.block_hash(tampered) not in {c["hash"] for c in checks}


@pytest.mark.parametrize(
    "bad",
    [
        {
            "items": [{**_item("sum", [(1, "m"), (2, "m")], 3, "m"), "note": "x"}]
        },  # an unknown key
        {
            "items": [
                _item(
                    "sum",
                    [(1, "m"), (2, "m")],
                    3,
                    "m",
                    label="This fails the code because it is wrong.",
                )
            ]
        },  # a sentence
        {
            "items": [_item("sum", [(1, "m"), (2, "m")], 3, "m", label="Wall too thin")]
        },  # a verdict
        {"items": [{**_item("sum", [(1, "m")], 1, "m"), "op": "integral"}]},
        {"items": []},
    ],
)
def test_a_block_that_is_not_a_calc_block_is_left_out_never_shown_raw_or_checked(bad):
    text, _c, checks = chat_visual_blocks.finalize(
        "Intro.\n```calc\n" + json.dumps(bad) + "\n```\nDone.", []
    )
    assert calc.LEFT_OUT in text and "```" not in text and checks == []


def test_the_ai_words_outside_the_block_are_never_changed():
    words = "The test pressure is 1.5 x 23.5 bar = 35 bar [S1]. Check it.\n\n"
    text, _c, _checks = chat_visual_blocks.finalize(
        words + _fence([_item("product", [(23.5, "bar"), (1.5, "")], 35, "bar")]), []
    )
    assert text.startswith(words.strip())


def test_a_calc_block_survives_the_claim_check_stash_and_restore():
    fence = _fence([_item("sum", [(12, "bar"), (3, "bar")], 15, "bar")], [1])
    stashed, blocks = chat_visual_blocks.stash(
        f"Line one [S1].\n{fence}\nLine two.", [{"text": "12 bar"}], kinds=("calc",)
    )
    assert "```" not in stashed and len(blocks) == 1
    assert "```calc" in chat_visual_blocks.restore(stashed, blocks)


def test_switch_off_no_lane_is_told_and_the_fence_stays_characters(monkeypatch):
    monkeypatch.setattr(settings, "chat_calc_check_enabled", False)
    assert (
        calc.prompt() == ""
        and "CALCULATIONS" not in chat_visual_blocks.visual_instructions()
    )
    fence = _fence([_item("sum", [(1, "m"), (2, "m")], 3, "m")])
    text, _c, checks = chat_visual_blocks.finalize(f"Hi.\n{fence}", [])
    assert fence in text and checks == []


def test_regexes_and_parser_are_fast_on_layout_spaces():
    start = time.monotonic()
    blob = " " * 50_000 + "x"
    chat_visual_blocks.finalize(f"```calc\n{blob}\n```", [])
    calc.parse_calc(blob)
    calc.fold(blob)
    calc._unit(blob)
    calc._value(blob)
    chat_visual_blocks.stash(f"```calc\n{blob}", [], kinds=("calc",))
    assert time.monotonic() - start < 2.0


# ---------------------------------------------------------------------------------------------------------- the prompt


def test_every_chat_lane_is_told_the_same_words():
    from app import chat_agentic, chat_answers, chat_claude_first

    assert (
        calc.PROMPT in chat_claude_first.system_prompt()
    )  # the Claude API lane (and the app's Claude-first turn)
    assert calc.PROMPT in chat_visual_blocks.visual_instructions()
    assert (
        calc.PROMPT in chat_answers._general_system()
    )  # a general question on any engine
    loop = chat_agentic.ChatInvestigation(
        "k", "invented", readable=frozenset(), selected=None
    )
    assert (
        loop.system_prompt().count(calc.PROMPT) == 1
    )  # the connected app's investigation
    assert (
        "[S" not in calc.PROMPT and '"value": 23.5' in calc.PROMPT
    )  # an invented example; no citation, no document content


def test_the_local_document_lane_is_told_the_same_words(monkeypatch):
    seen = []
    monkeypatch.setattr(
        chat_model,
        "generate",
        lambda system, prompt, **kw: seen.append(system) or {"response": "x"},
    )
    with answer_mod.chat_calc():
        answer_mod._call_model("invented")
    answer_mod._call_model("invented")
    assert (
        calc.PROMPT in seen[0] and calc.PROMPT not in seen[1]
    )  # a technical-query draft (no chat_calc) is not told


# ---------------------------------------------------------------------------------------------------------- the app's reader

APP_ANSWER = (
    "The test pressure is 35.25 bar.\n"
    + _fence([_item("product", [(23.5, "bar"), (1.5, "")], 35.25, "bar", ["In 2"])])
    + "\nWhat I'd do: confirm the factor."
)


@pytest.mark.parametrize(
    "wrap", ["{json}", "```json\n{json}\n```", "  ```json\n{json}\n```\n"]
)
def test_an_app_style_reply_is_read_by_the_lanes_real_reader_and_checked(wrap):
    raw = wrap.replace("{json}", json.dumps({"text": APP_ANSWER}))
    for text in (
        claude_host.tool_answer(raw, [])[0],
        claude_host._answer_text(raw, False),
    ):
        assert text == APP_ANSWER.strip()
        res = {"answer_type": "general", "answer": text, "verification": None}
        chat_visual_blocks.finalize_result(res, [])
        assert [c["calc"]["items"][0]["state"] for c in res["visual_checks"]] == [
            "agree"
        ]


def test_the_reader_still_shows_two_fences_or_words_around_one_whole():
    two = '```json\n{"text": "a"}\n```\n```json\n{"text": "b"}\n```'
    words = 'Words.\n```json\n{"text": "x ```calc\\n{}\\n``` y"}\n```'
    for reply in (two, words):
        assert claude_host._answer_text(reply, False) == reply.strip()


# ---------------------------------------------------------------------------------------------------------- Local, end to end


def test_local_chat_ask_end_to_end_stores_and_returns_the_server_record(monkeypatch):
    client = TestClient(app)
    upload(client)
    convo = client.post("/api/conversations").json()["id"]
    told = []
    reply = "The NDFT is 450 um [S1].\n" + _fence(
        [_item("convert", [(450, "um")], 0.45, "mm", label="DFT in mm")], [1]
    )

    def local(system, prompt, **kw):
        told.append(system)
        return {"response": reply, "model": "invented-local", "provider": "ollama"}

    monkeypatch.setattr(chat_model, "generate", local)
    body = client.post(
        f"/api/conversations/{convo}/ask",
        json={
            "question": "what is the NDFT for coating system no. 4",
            "tier": "generated",
            "model": "local",
        },
    ).json()
    assert told and calc.PROMPT in told[-1]
    stored = client.get(f"/api/conversations/{convo}").json()["messages"][-1]
    for text, checks in (
        (body["answer"], body["visual_checks"]),
        (stored["text"], stored["visual_checks"]),
    ):
        raw = re.search(r"```calc\n(.*?)\n```", text, re.S).group(1)
        (record,) = [c for c in checks if c.get("kind") == "calc"]
        assert record["hash"] == chat_visual_blocks.block_hash(raw)
        assert (
            record["calc"]["items"][0]["state"] == "agree"
            and record["calc"]["items"][0]["code_value"] == "0.45"
        )
        assert record["state"] == "found" and record["checked"] == [450]


# ---------------------------------------------------------------------------------------------------------- screen parity


def test_the_fence_kinds_are_the_same_list_on_the_server_and_the_screen():
    ts = (ROOT / "frontend/src/components/chat/visual/visualSpec.ts").read_text()
    listed = re.search(r"export const BLOCK_KINDS = \[([^\]]*)\] as const", ts).group(1)
    assert tuple(re.findall(r'"([a-z]+)"', listed)) == chat_visual_blocks.BLOCK_KINDS
    markdown = (ROOT / "frontend/src/components/chat/Markdown.tsx").read_text()
    assert "isBlockKind(lang)" in markdown


def test_the_only_prompt_change_is_the_calc_instruction(monkeypatch):
    from app import chat_agentic, chat_answers, chat_claude_first

    def prompts():
        loop = chat_agentic.ChatInvestigation(
            "k", "invented", readable=frozenset(), selected=None
        )
        return [
            chat_visual_blocks.visual_instructions(),
            chat_answers._general_system(),
            chat_claude_first.system_prompt(),
            loop.system_prompt(),
        ]

    on = prompts()
    monkeypatch.setattr(settings, "chat_calc_check_enabled", False)
    off = prompts()
    assert [p.replace(calc.PROMPT, "", 1) for p in on] == off and all(
        calc.PROMPT in p for p in on
    )

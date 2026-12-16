"""Which AI wrote each answer (owner, 16 Dec 2026): the label follows the run's or answer's own record, never a setting."""

from __future__ import annotations

import json
import re
from pathlib import Path

from openpyxl import Workbook

from app import aim_review_local_view as LV
from app import aim_review_sheet, chat_presentation, model_words
from app.config import settings

APP_STEP = {
    "step": "aim_checklist",
    "model": "claude (through MCP) inv-app-1",
    "engine": "claude_mcp",
    "ok": True,
}
APP_UNNAMED = {
    "step": "aim_attack",
    "model": "claude (through MCP; model not reported)",
    "engine": "claude_mcp",
    "ok": True,
}
API_STEP = {"step": "aim_judge", "model": "claude-inv-api-2", "engine": "", "ok": True}
OLD_STEP = {"step": "aim_write", "model": "", "engine": "", "ok": True}
LOCAL_STEP = {
    "step": "aim_select",
    "model": "inv-local:9b",
    "engine": "local",
    "ok": True,
}
FAILED = {"step": "aim_edit", "model": "claude-inv-api-2", "engine": "", "ok": False}


def _run(*calls):
    return {"calls_json": json.dumps(list(calls))}


def test_each_step_names_the_engine_and_model_its_own_call_recorded(monkeypatch):
    # settings that say something else change nothing: the label reads the record
    monkeypatch.setattr(
        settings, "claude_reasoning_model", "inv-setting-model", raising=False
    )
    got = LV.written_by(
        _run(APP_STEP, APP_UNNAMED, API_STEP, OLD_STEP, LOCAL_STEP, FAILED)
    )
    words = {s["step"]: s["words"] for s in got["steps"]}
    assert words["checklist"] == "Claude (inv-app-1) through the Claude app"
    assert words["attack"] == "Claude (model not recorded) through the Claude app"
    assert words["judge"] == "Claude (claude-inv-api-2) through the Claude API"
    assert (
        words["writer"] == "Claude (model not recorded) through the Claude API"
    )  # an old record: no model
    assert words["choose"] == "the AI on this computer (inv-local:9b)"
    assert "editor" not in words  # a failed call wrote nothing
    assert "inv-setting-model" not in got["sentence"]
    assert got["sentence"].endswith("numbers and quotes — code.")
    assert "checklist — Claude (inv-app-1) through the Claude app" in got["sentence"]


def test_a_run_with_no_calls_says_nothing_invented():
    assert LV.written_by({"calls_json": "[]"}) == {"steps": [], "sentence": None}
    assert LV.written_by({}) == {"steps": [], "sentence": None}


def test_the_team_sheet_carries_it_and_the_contractor_copy_never_does():
    ws = Workbook().active
    model = {
        "counts": {
            "points": 1,
            "comments": 1,
            "boundary": "invented",
            "by_severity": {},
            "by_shown_label": {},
        },
        "cost": {"usd": 0.0},
        "books": [],
        "not_held": [],
        "unlisted_books": {"sentence": None},
        "status": "done",
        "identity": {},
        "method": "m",
        "signoff": None,
        "measured": None,
        "engine": {"local": False, "written_by": LV.written_by(_run(APP_STEP))},
    }
    aim_review_sheet._summary(ws, model)
    rows = {str(r[0].value): str(r[1].value) for r in ws.iter_rows() if r[0].value}
    assert rows["Written by"] == model["engine"]["written_by"]["sentence"]
    assert "Claude (inv-app-1) through the Claude app" in rows["Written by"]
    app_dir = Path(__file__).resolve().parents[1] / "app"
    for name in ("aim_review_client_crs.py", "aim_review_contractor.py"):
        text = (app_dir / name).read_text()
        assert (
            "written_by" not in text
            and "Written by" not in text
            and "model_words" not in text
        )


JUNK = [
    "/Users/inv/secret-doc.pdf",
    "inv@example.test",
    "<b>x</b>",
    "a" * 3000,
    "claude\nopus",
    'inv"quote',
    '=HYPERLINK("http://x")',
    "-cmd",
    "C:\\inv\\doc.pdf",
]


def test_a_junk_model_name_is_never_shown_on_chat_or_the_review_sheet():
    for junk in JUNK:
        for kind in (model_words.APP, model_words.API, model_words.LOCAL):
            assert (
                junk[:20] not in model_words.words(kind, junk)
                or junk[:20].strip() == ""
            )
            assert "(model not recorded)" in model_words.words(kind, junk)
        for rec in (
            {"model": junk, "provider": "ollama"},
            {"model": junk, "provider": "claude"},
            {"model": "claude (through MCP) " + junk, "provider": "claude"},
        ):
            assert "model not recorded" in chat_presentation.engine(rec)["words"]
        calls = [
            {"step": "aim_judge", "model": junk, "engine": e, "ok": True}
            for e in ("", "local", "claude_mcp")
        ]
        sentence = LV.written_by(_run(*calls))["sentence"]
        assert "model not recorded" in sentence and junk[:12] not in sentence
    assert model_words.safe_name("claude-opus-x 1m") == "claude-opus-x 1m"
    assert model_words.safe_name("qwen3.5:9b-q4_K_M") == "qwen3.5:9b-q4_K_M"


def test_model_words_one_wording():
    assert (
        model_words.words(model_words.APP, None)
        == "Claude (model not recorded) through the Claude app"
    )
    assert model_words.app_model_name("claude (through MCP) x-1") == "x-1"
    assert model_words.app_model_name("claude (through MCP)") is None
    assert re.fullmatch(
        r"Claude \(.+\) through the Claude API", model_words.words(model_words.API, "m")
    )


def test_chat_label_follows_the_answer_record_not_the_setting(monkeypatch):
    monkeypatch.setattr(
        settings, "claude_reasoning_model", "inv-setting-model", raising=False
    )
    got = chat_presentation.engine(
        {"model": "claude (through MCP) inv-app-1", "provider": "claude"}
    )
    assert got["words"] == "Claude (inv-app-1) through the Claude app"
    assert (
        chat_presentation.engine({"model": "inv-local:9b", "provider": "ollama"})[
            "words"
        ]
        == "the AI on this computer (inv-local:9b)"
    )
    # an older generated record without a model
    assert chat_presentation.engine({"answer_type": "generated", "provider": "ollama"})[
        "words"
    ].endswith("(model not recorded)")

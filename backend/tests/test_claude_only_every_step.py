"""CLAUDE-ONLY REASONING (owner, 16 Dec 2026): EVERY moved AI step, run through its OWN request builder, the REAL Claude-app provider
(`claude_host.HostProvider`, no stub of the step's call) and its OWN reader, with a connected app played by a thread that answers the
way the app really writes: a sentence, a fenced JSON block built from the request's own schema, a closing line (REVIEW.md rule).

A step whose request lacks an argument, a schema or its own step name fails here: the app is never handed it, its step name is not the
expected one, or the step's reader rejects the answer. Invented values only; no network, no model."""

from __future__ import annotations

import json
import threading
import time

import pytest

from app import (
    ai_engineering_check,
    ai_review_pass,
    ai_task_runner,
    answerability,
    claude_api,
    claude_approved,
    claude_only,
    claude_spend,
    clause_review,
    clause_review_claude,
    comparison,
    cross_doc_meaning,
    crs_wording,
    datasheet_ai,
    match_claude,
)
from app import reasoning_provider as rp
from app.ai_requirements import TASK as REQUIREMENTS_TASK
from app.aim_review import host_queue
from app.config import settings

_SCHEMA_HEAD = "matching this schema:\n"


def _instance(schema: dict):
    """A minimal value that satisfies `schema` (objects, lists, strings, numbers, enums, nullable types)."""
    if not isinstance(schema, dict):
        return None
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    for key in ("anyOf", "oneOf"):
        if schema.get(key):
            return _instance(schema[key][0])
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object" or (kind is None and "properties" in schema):
        props = schema.get("properties") or {}
        return {k: _instance(v) for k, v in props.items()}
    if kind == "array":
        n = int(schema.get("minItems") or 0)
        return [_instance(schema.get("items") or {}) for _ in range(n)]
    if kind == "string":
        return "x" * max(1, int(schema.get("minLength") or 1))
    if kind == "integer":
        return int(schema.get("minimum") or 0)
    if kind == "number":
        return float(schema.get("minimum") or 0)
    if kind == "boolean":
        return False
    return None


def _app_answer(req: dict) -> str:
    """How the connected app writes: words, the answer, words. A free-text step gets a sentence."""
    instructions = req.get("instructions") or ""
    if _SCHEMA_HEAD not in instructions:
        return "Here is my answer.\nThe invented clause asks for nothing more.\nThat is all."
    schema = json.loads(instructions.split(_SCHEMA_HEAD, 1)[1].strip())
    body = json.dumps(_instance(schema))
    return f"Here is my reading of the invented material.\n```json\n{body}\n```\nThat is all I found."


@pytest.fixture
def app_lane(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(settings, "answer_judge_enabled", True)
    monkeypatch.setattr(
        claude_spend, "_refuse_unapproved", lambda *a, **k: None
    )  # the send gate: its own tests, and the REAL gate for the moved steps in test_claude_only_real_gate.py
    monkeypatch.setattr(claude_approved, "carried_hashes", lambda: {})
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(ai_task_runner, "cached_answer", lambda key: None)
    monkeypatch.setattr(ai_task_runner, "store_answer", lambda *a, **k: None)

    def no_local(*_a, **_k):
        raise AssertionError("the local model was asked to reason")

    monkeypatch.setattr(rp.OllamaProvider, "reason", no_local)
    root = tmp_path / "mcp_host"
    seen: list[dict] = []
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append(req)
            host_queue.submit_answer(
                root, req["id"], _app_answer(req), "invented-host-model"
            )

    host_queue.touch_alive(root)
    threading.Thread(target=loop, daemon=True).start()
    yield seen
    stop.set()


REQ = {
    "id": "req-1",
    "requirement_text": "The invented casing shall be rated 9.9 bar.",
    "clause": "9.9",
    "standard": "INV-STD-1",
}
PASSAGES = [{"id": "p1", "page": 1, "text": "Invented casing rating 9.9 bar.", "quote": "9.9 bar", "chunk_id": "c1",
             "document_id": "d1", "filename": "invented.pdf"}]  # fmt: skip


def _matcher():
    requirement = {
        "text": "Design pressure shall be stated.",
        "field": "design pressure",
    }
    candidates = [{"field_name": "design pressure", "value": "9.9", "unit": "bar"}]
    out, why = comparison._ask_model_once(requirement, candidates)
    assert why is None, why
    return out


def _datasheet():
    out = datasheet_ai.read_page_text_with_ai(
        "Design pressure 9.9 bar\nDesign temperature 99 C", 1, "claude"
    )
    assert not out.get("error"), out.get("error")
    return out


def _crs_wording():
    row = {
        "standard_reference": "INV-STD-1 9.9",
        "page_section": "page 1",
        "comment": "State the design pressure.",
    }
    text, why, _model = crs_wording._ask(
        rp.get_provider("labelling", step=crs_wording.STEP), row
    )
    assert why != crs_wording.MALFORMED and isinstance(text, str), why
    return text


def _review_pass():
    provider, local = ai_review_pass._provider()
    assert local is None
    proposals, why, _model = ai_review_pass._ask(provider, "Invented rows to check.")
    assert why is None and isinstance(proposals, list), why
    return proposals


def _engineering_check():
    provider = rp.get_provider("reasoning", step=ai_engineering_check.STEP)
    packet = ai_engineering_check._opinion_packet(
        [], {1: "Invented page text 9.9 bar."}, []
    )
    items = ai_engineering_check.parse(provider.reason(packet).text)
    assert items is not None
    return items


def _clause_review_local_path():
    provider = rp.local_provider(timeout=5.0, step=clause_review.STEP)
    packet = clause_review_claude.packet_for("procedure", REQ, PASSAGES)
    answer = clause_review._parse(provider.reason(packet).text)
    assert answer is not None
    return answer


def _clause_review_claude_path():
    provider = rp.claude_for_task(
        clause_review_claude._engine(), step=clause_review_claude.STEP
    )
    packet = clause_review_claude.packet_for("procedure", REQ, PASSAGES)
    answer = clause_review._parse(provider.reason(packet).text)
    assert answer is not None
    return answer


def _cross_doc():
    answers, _model = cross_doc_meaning.ask(cross_doc_meaning._provider(), [])
    return answers


def _ai_task():
    result = ai_task_runner.run_task(
        REQUIREMENTS_TASK,
        "The invented casing shall be rated 9.9 bar.",
        use_cache=False,
    )
    assert "JSON" not in str(result.reason or "") and "shape" not in str(
        result.reason or ""
    ), result.reason
    return result


def _recheck():
    text = claude_api._local_recheck_call()("Re-check the invented finding.")
    assert "invented clause" in text
    return text


def _judge():
    provider = answerability.judge_provider()
    response = provider.reason(
        answerability._judge_packet("Is it rated 9.9 bar?", PASSAGES)
    )
    assert not rp.schema_errors(
        response.text, answerability.JUDGE_SCHEMA
    ) and json.loads(response.text)
    return response


def _applicability():
    from app import applicability, applicability_reasoning

    record = {
        "covered_equipment": [
            {"term": "invented pump", "quote": "applies to invented pumps", "page": 1}
        ]
    }
    step = applicability.SCOPE_REASONING_STEP
    out = applicability_reasoning.decide_by_reasoning(
        record, "invented pump", rp.get_provider("reasoning", step=step), step=step
    )
    assert "invalid or unavailable" not in str(out), out
    return out


def _chat_intent():
    from app import chat_continuation

    decision = chat_continuation.decide(
        "And the invented pump?",
        "user: What is the invented valve rating?",
        model="claude",
    )
    assert decision is not None
    return decision


def _tq_questions():
    from app import technical_query_questions

    return technical_query_questions._ask(
        "Invented attachment page: Q1. Confirm the invented pump rating."
    )


def _rule_equipment_scope():
    import types

    from app import rule_equipment_scope

    vocab = types.SimpleNamespace(kind={"x": "equipment"})
    # the app's minimal answer names no type: the code then leaves the clause unknown (its checks are its own test's)
    return rule_equipment_scope.ask_local_model(
        {
            "requirement_text": "The invented x shall run.",
            "standard_document_id": "inv-book",
        },
        vocab=vocab,
    )


def _vision_reader():
    from app import vision_reader

    provider, why = vision_reader.provider()
    assert why is None, why
    image = rp.PageImage(
        media_type="image/png", data="aW52ZW50ZWQ=", width=10, height=10
    )
    kind, fields = vision_reader.parse(
        provider.reason(vision_reader.packet_for(image, 1)).text
    )
    assert kind is not None and isinstance(fields, list), kind
    return fields


#: (the step, what runs it end to end, the step name the app must be handed)
STEPS = [
    ("matcher", _matcher, match_claude.MATCH_STEP),
    ("datasheet reader", _datasheet, datasheet_ai.STEP),
    ("CRS wording", _crs_wording, crs_wording.STEP),
    ("engineering review pass", _review_pass, ai_review_pass.STEP),
    ("AI engineering check", _engineering_check, ai_engineering_check.STEP),
    ("clause review (local path)", _clause_review_local_path, clause_review.STEP),
    (
        "clause review (Claude path)",
        _clause_review_claude_path,
        clause_review_claude.STEP,
    ),
    ("cross-paper meaning", _cross_doc, cross_doc_meaning.STEP),
    ("AI task (requirements)", _ai_task, f"ai_task:{REQUIREMENTS_TASK.name}"),
    ("finding re-check", _recheck, claude_api.STEP_RECHECK),
    ("answer judge", _judge, answerability.JUDGE_STEP),
    ("applicability scope reasoning", _applicability, "scope-reasoning-decide"),
    ("chat intent step", _chat_intent, "chat"),
    ("technical query question proposing", _tq_questions, "technical_query_questions"),
    ("rule clause equipment scope", _rule_equipment_scope, "rule_equipment_scope"),
    ("page picture reader", _vision_reader, "b4-vision"),
]


@pytest.mark.parametrize("name,run,step", STEPS, ids=[s[0] for s in STEPS])
def test_every_moved_step_reaches_the_app_under_its_own_name_and_reads_the_apps_answer(
    app_lane, name, run, step
):
    run()
    assert app_lane, f"{name}: the connected app was never handed the request"
    assert {r["step"] for r in app_lane} == {step}, (
        f"{name}: asked under {sorted({r['step'] for r in app_lane})}"
    )


def test_a_reasoning_request_without_a_step_name_is_not_sent(app_lane):
    with pytest.raises(rp.ProviderRefused):
        claude_only.app_provider().reason(
            rp.Packet(prompt="Invented.", num_ctx=1, num_predict=10)
        )
    assert not app_lane

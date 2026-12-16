"""CLAUDE-ONLY REASONING, NO PAID API, NO LOCAL REASONING (owner, 16 Dec 2026): the guard over every reasoning call site.

  * THE PAID API. Every billed request of `reader_transport` (a Messages call, a stream, a batch create) is refused before a client is
    built, whatever the flags, the key, the engine settings or the way back say. Every Claude-API route of the app ends there, so
    every one is refused; the three `claude_api` review routes say so in plain words before anything is built.
  * THE LOCAL MODEL. Every call that asks the local engine to WRITE (`/api/generate`, `/api/chat`) sits in a function that asks
    `claude_only` first (it refuses while Claude-only holds), or is on the short list below of calls that reason about nothing (an
    unload with an empty prompt, a readiness probe with no document). `OllamaProvider` itself refuses (the chokepoint of every
    factory and script that builds one).
  * Moved steps: the rule-clause equipment scope and the page-picture reader now run on the connected Claude app under their own
    step names, and read the app's own style of answer.
  * The screens: "Claude app (<model>)" or "waiting for the Claude app", never "local", for the engine of the AI steps.

Invented values only. No network, no model."""

from __future__ import annotations

import ast
import json
import threading
import time
import types
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException

from app import (
    analysis,
    chat_model,
    claude_api,
    claude_approved,
    claude_connection,
    claude_host,
    claude_only,
    claude_spend,
    comparison,
    match_claude,
    model_transport,
    reader_transport,
    review_engine,
    review_engine_general,
    rule_equipment_scope,
    vision_reader,
)
from app import reasoning_provider as rp
from app.aim_review import host_queue
from app.config import settings

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent

APP_STYLE_SCOPE = (
    "I read the invented clause.\n```json\n"
    + json.dumps({"types": ["invented pump"], "quote": "invented pump casing"})
    + "\n```\nThat is the equipment it is written for."
)


@pytest.fixture
def only(monkeypatch, tmp_path):
    """Claude-only reasoning on (the production default), the app lane on, the send gate stubbed (its own tests prove it)."""
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(
        claude_spend, "_refuse_unapproved", lambda *a, **k: None
    )  # the REAL gate: test_claude_only_real_gate.py
    monkeypatch.setattr(
        claude_approved, "carried_hashes", lambda: {}
    )  # no library here; the audit line is the real gate file's
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)

    def no_socket(*_a, **_k):
        raise AssertionError("the local model was called")

    for name in ("post_json", "post_json_retrying", "stream_json"):
        monkeypatch.setattr(model_transport, name, no_socket)
    return tmp_path / "mcp_host"


def _app(root: Path, answer, seen: list):
    """A connected app played by a thread: answers every request with `answer(request)`."""
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            seen.append(req)
            host_queue.submit_answer(
                root, req["id"], answer(req), "invented-host-model"
            )

    host_queue.touch_alive(root)
    threading.Thread(target=loop, daemon=True).start()
    return stop


# ------------------------------------------------------------------------------------------------------------- the paid API


def test_the_paid_api_refusal_is_on_in_the_source_and_has_no_switch():
    source = (BACKEND / "app" / "reader_transport.py").read_text(encoding="utf-8")
    assert "\n_PAID_API_REFUSED = True\n" in source
    assert reader_transport._PAID_API_REFUSED is True
    # nothing reads a setting to turn it back on: the flag is only ever read, never assigned, outside its definition
    assert (
        source.count("_PAID_API_REFUSED") == 3
    )  # the comment, the definition, the check in `refuse_paid`


def _billed_functions_call_refuse_paid_first() -> dict[str, bool]:
    tree = ast.parse(
        (BACKEND / "app" / "reader_transport.py").read_text(encoding="utf-8")
    )
    found: dict[str, bool] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in (
            "_send",
            "stream",
            "batch_create",
        ):
            calls = [
                n.func.id
                for stmt in node.body[:4]
                for n in ast.walk(stmt)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            ]
            found[node.name] = "refuse_paid" in calls
    return found


def test_every_billed_request_of_the_transport_is_refused_first():
    assert _billed_functions_call_refuse_paid_first() == {
        "_send": True,
        "stream": True,
        "batch_create": True,
    }


def test_every_billed_request_is_refused_with_everything_switched_on(monkeypatch):
    """Flags, key, provider claude, the way back on: still refused, and no client is ever built."""
    monkeypatch.setattr(reader_transport, "available", lambda: True)
    monkeypatch.setattr(settings, "local_reasoning_enabled", True)
    monkeypatch.setattr(settings, "reasoning_provider", "claude")

    def no_client(*_a, **_k):
        raise AssertionError("an HTTP client was built for the paid API")

    monkeypatch.setattr(reader_transport.httpx, "Client", no_client)
    send = reader_transport.transport()
    with pytest.raises(reader_transport.PaidApiRefused) as one:
        send(
            "https://api.anthropic.com/v1/messages",
            headers={},
            body={"model": "m"},
            timeout=5.0,
        )
    with pytest.raises(reader_transport.PaidApiRefused):
        next(
            iter(
                reader_transport.stream(
                    "https://api.anthropic.com/v1/messages",
                    headers={},
                    body={},
                    timeout=5.0,
                )
            )
        )
    with pytest.raises(reader_transport.PaidApiRefused):
        reader_transport.batch_create(
            "https://api.anthropic.com/v1/messages", headers={}, requests=[{}]
        )
    assert str(one.value) == reader_transport.PAID_API_WORDS
    assert reader_transport.unbilled(
        one.value
    )  # never sent: `claude_spend.metered` charges nothing


def test_a_refused_api_call_is_shown_in_plain_words():
    try:
        try:
            reader_transport.refuse_paid()
        except reader_transport.PaidApiRefused as exc:
            raise rp.ProviderRefused("claude: TransportRefused: x") from exc
    except rp.ProviderRefused as wrapped:
        assert rp.refused_words(wrapped) == reader_transport.PAID_API_WORDS


@pytest.mark.parametrize(
    "step",
    [
        claude_api.STEP_SELECT_STANDARDS,
        claude_api.STEP_READ_DATASHEET,
        claude_api.STEP_RECHECK,
    ],
)
def test_the_three_claude_api_review_routes_refuse_in_plain_words(monkeypatch, step):
    monkeypatch.setattr(
        reader_transport,
        "transport",
        lambda: (_ for _ in ()).throw(AssertionError("transport built")),
    )
    with pytest.raises(HTTPException) as refused:
        claude_api._model_call_or_409(step)
    assert refused.value.status_code == 409
    assert reader_transport.PAID_API_WORDS in json.dumps(refused.value.detail)


def test_the_re_check_route_runs_on_the_app_under_claude_only(only):
    seen: list = []
    stop = _app(
        only,
        lambda r: "Here is my re-check.\nThe invented finding stands.\nDone.",
        seen,
    )
    try:
        text = claude_api._local_recheck_call()("Re-check the invented finding.")
    finally:
        stop.set()
    assert "invented finding" in text and {r["step"] for r in seen} == {
        claude_api.STEP_RECHECK
    }


# ------------------------------------------------------------------------------------------------------------- the local model

#: Calls that ask the local engine to write but REASON ABOUT NOTHING: (file, function) -> why.
NON_REASONING = {
    (
        "backend/app/ai_task_runner.py",
        "_unload",
    ): "unloads the model: an empty prompt, keep_alive 0",
    (
        "backend/app/model_memory.py",
        "unload",
    ): "unloads the model: an empty prompt, keep_alive 0",
    (
        "backend/app/aim_review/local_model.py",
        "_unload",
    ): "unloads the model: an empty prompt",
    (
        "backend/app/aim_review/local_model.py",
        "_probe",
    ): "readiness probe: a fixed tiny prompt, no document",
    (
        "scripts/reextract_rule_equipment_scope.py",
        "_unload_models",
    ): "unloads the model at the end: an empty prompt",
}
WRITE_PATHS = ("/api/generate", "/api/chat")
SEND_NAMES = ("post_json", "post_json_retrying", "stream_json")
#: What a guarded function names: `claude_only` itself, the engine's own check, or the matcher's `on_claude()` (true whenever
#: Claude-only holds: `test_the_matchers_guard_is_claude_only` below).
GUARD_MARKS = ("claude_only", "_local_reasoning_allowed", "match_claude.on_claude()")


def _write_calls():
    """[(file, enclosing function chain, call node source)] of every call that asks the local engine to write."""
    out = []
    files = (
        sorted((BACKEND / "app").rglob("*.py"))
        + sorted((REPO / "scripts").rglob("*.py"))
        + sorted((BACKEND / "tools").rglob("*.py"))
    )
    for path in files:
        rel = path.relative_to(REPO).as_posix()
        if (
            rel.startswith("scripts/mutations/")
            or rel == "backend/app/model_transport.py"
        ):
            continue
        source = path.read_text(encoding="utf-8")
        if "/api/generate" not in source and "/api/chat" not in source:
            continue
        tree = ast.parse(source)

        def visit(node, chain):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    visit(child, [*chain, child])
                    continue
                if (
                    isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Attribute)
                    and child.func.attr in SEND_NAMES
                    and child.args
                    and isinstance(child.args[0], ast.Constant)
                    and child.args[0].value in WRITE_PATHS
                ):
                    out.append((rel, chain, source))
                visit(child, chain)

        visit(tree, [])
    return out


def test_every_local_write_call_is_guarded_by_claude_only_or_reasons_about_nothing():
    calls = _write_calls()
    assert (
        len(calls) >= 8
    )  # the walk found the call sites (a broken walk finds none and proves nothing)
    unguarded = []
    for rel, chain, source in calls:
        name = chain[-1].name if chain else "<module>"
        if (rel, name) in NON_REASONING:
            continue
        guarded = any(
            any(m in (ast.get_source_segment(source, fn) or "") for m in GUARD_MARKS)
            for fn in chain
        )
        if not guarded:
            unguarded.append(f"{rel}:{name}")
    assert not unguarded, (
        f"a local reasoning call not guarded by claude_only: {unguarded}"
    )


def test_the_non_reasoning_list_names_real_calls():
    """Every allowed entry still exists (a stale entry would allow a new call under an old name)."""
    present = {
        (rel, chain[-1].name if chain else "<module>")
        for rel, chain, _ in _write_calls()
    }
    assert set(NON_REASONING) <= present, set(NON_REASONING) - present


def test_the_local_engine_itself_refuses_to_reason(only):
    packet = rp.Packet(
        prompt="Invented.", num_ctx=1024, num_predict=10, step="invented-step"
    )
    with pytest.raises(rp.LocalReasoningOff):
        rp.OllamaProvider().reason(packet)
    with pytest.raises(rp.LocalReasoningOff):
        rp.OllamaProvider().stream(packet, lambda _t: None)


def test_the_direct_local_writers_refuse_before_any_call(only, monkeypatch):
    with pytest.raises(rp.LocalReasoningOff):
        chat_model.generate(
            "Write.", "Invented.", temperature=0.0, engine=rp.LocalOffProvider()
        )
    with pytest.raises(rp.LocalReasoningOff):
        analysis.ollama_generate("Write.", "Invented passages.")


def test_the_matchers_guard_is_claude_only(only, monkeypatch):
    """The matcher's local path sits behind `match_claude.on_claude()`, which holds whenever Claude-only does, whatever MATCH_ENGINE."""
    monkeypatch.setattr(settings, "match_engine", "ollama")
    assert match_claude.on_claude()
    assert "if match_claude.on_claude():" in Path(comparison.__file__).read_text(
        encoding="utf-8"
    )


# ------------------------------------------------------------------------------------------------------------- moved steps


def test_the_rule_equipment_scope_runs_on_the_app_and_reads_its_answer(only):
    seen: list = []
    stop = _app(only, lambda r: APP_STYLE_SCOPE, seen)
    vocab = types.SimpleNamespace(
        kind={"invented pump": "equipment", "invented valve": "equipment"}
    )
    try:
        out = rule_equipment_scope.ask_local_model(
            {
                "requirement_text": "The invented pump casing shall be rated 9.9 bar.",
                "standard_document_id": "inv-book",
                "page": 3,
            },
            vocab=vocab,
        )
    finally:
        stop.set()
    assert {r["step"] for r in seen} == {rule_equipment_scope.APP_STEP}
    assert out == {
        "types": ["invented pump"],
        "quote": "invented pump casing",
        "page": 3,
        "method": rule_equipment_scope.MODEL,
    }


def test_the_rule_equipment_scope_still_checks_the_apps_answer(only):
    """An answer naming a type outside the vocabulary, or a quote not in the clause, is thrown away by code as before."""
    bad = (
        "Here.\n```json\n"
        + json.dumps({"types": ["invented boiler"], "quote": "not in the clause"})
        + "\n```\nDone."
    )
    seen: list = []
    stop = _app(only, lambda r: bad, seen)
    vocab = types.SimpleNamespace(kind={"invented pump": "equipment"})
    try:
        out = rule_equipment_scope.ask_local_model(
            {
                "requirement_text": "The invented pump shall run.",
                "standard_document_id": "inv-book",
            },
            vocab=vocab,
        )
    finally:
        stop.set()
    assert seen and out is None


def test_the_rule_equipment_scope_lane_off_leaves_the_clause_unknown(only, monkeypatch):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
    vocab = types.SimpleNamespace(kind={"invented pump": "equipment"})
    assert (
        rule_equipment_scope.ask_local_model(
            {
                "requirement_text": "The invented pump shall run.",
                "standard_document_id": "inv-book",
            },
            vocab=vocab,
        )
        is None
    )


def test_the_page_picture_reader_runs_on_the_app_and_reads_its_answer(only):
    provider, why = vision_reader.provider()
    assert isinstance(provider, claude_host.HostProvider) and why is None
    answer = {
        "page_kind": "datasheet",
        "fields": [{"label": "Design pressure", "value": "9.9", "unit": "bar"}],
    }
    seen: list = []
    stop = _app(
        only,
        lambda r: (
            "I read the page.\n```json\n" + json.dumps(answer) + "\n```\nThat is all."
        ),
        seen,
    )
    image = rp.PageImage(
        media_type="image/png", data="aW52ZW50ZWQ=", width=10, height=10
    )
    try:
        response = provider.reason(vision_reader.packet_for(image, 1))
    finally:
        stop.set()
    assert {r["step"] for r in seen} == {vision_reader.VISION_STEP}
    assert seen[0].get("images")  # the picture itself was handed to the app
    kind, fields = vision_reader.parse(response.text)
    assert kind == "datasheet" and fields == answer["fields"]


def test_the_page_picture_reader_status_names_the_app_never_the_api(only, monkeypatch):
    monkeypatch.setattr(settings, "geometry_reader_enabled", True)
    monkeypatch.setattr(
        reader_transport,
        "list_models",
        lambda **_k: (_ for _ in ()).throw(AssertionError("API probed")),
    )
    status = vision_reader.reader_status(force=True)
    assert status["ready"] and status["reason"] == vision_reader.APP_READY_REASON
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
    assert vision_reader.reader_status(force=True)["state"] == "APP_OFF"
    assert vision_reader.provider()[0] is None and vision_reader.switched_off()


# ------------------------------------------------------------------------------------------------------------- the screens


def test_the_engine_words_name_the_app_and_its_model_or_say_waiting(only):
    assert (
        claude_only.engine_words(enabled=True, connected=False)
        == "waiting for the Claude app"
    )
    assert (
        claude_only.engine_words(enabled=True, connected=True, model="invented-model-1")
        == "Claude app (invented-model-1)"
    )
    assert claude_only.engine_words(enabled=True, connected=True, model="<script>") == (
        f"Claude app ({claude_only.MODEL_NOT_REPORTED})"
    )
    assert "local" not in claude_only.engine_words(
        enabled=False, connected=False
    ).replace("AI on this computer", "")


def test_the_connection_state_says_which_engine_answers(only):
    assert claude_connection.state_of()["engine_words"] == "waiting for the Claude app"
    seen: list = []
    stop = _app(only, lambda r: "Done.", seen)
    try:
        packet = rp.Packet(
            prompt="Invented.", num_ctx=1024, num_predict=10, step="invented-step"
        )
        claude_only.app_provider("invented-step").reason(packet)
    finally:
        stop.set()
    assert (
        claude_connection.state_of()["engine_words"]
        == "Claude app (invented-host-model)"
    )


def test_the_general_plan_without_the_app_lane_is_refused_never_the_api_or_local(only):
    facts = review_engine.Facts(kind="datasheet", mcp_host=False, provider="claude", agent_engine_claude=True,
                                lane_open=True, paper_approved=True, local_reasoning=False)  # fmt: skip
    plan = review_engine_general.decide_general(
        "claude", review_engine_general.narrowed("claude", facts)
    )
    assert plan.refused_code == "APP_OFF"
    assert all(p.engine != review_engine.ON_CLAUDE for p in plan.parts)
    app_facts = review_engine.Facts(
        kind="datasheet", mcp_host=True, local_reasoning=False
    )
    with_app = review_engine_general.decide_general(
        "claude", review_engine_general.narrowed("claude", app_facts)
    )
    assert (
        with_app.part(review_engine.AI_REVIEW).why
        == review_engine_general.GENERAL_ON_CLAUDE_MCP
    )


def test_the_old_method_never_puts_its_api_reviewer_or_local_ai_on_the_plan(
    only, monkeypatch
):
    monkeypatch.setattr(settings, "review_old_engine_enabled", True)
    facts = review_engine.Facts(kind="datasheet", mcp_host=True, provider="claude", agent_engine_claude=True, lane_open=True,
                                paper_approved=True, local_reasoning=False)  # fmt: skip
    plan = review_engine.decide("automatic", facts)
    ai = plan.part(review_engine.AI_REVIEW)
    assert (
        ai.engine == review_engine.NOT_RUN and ai.why == claude_only.OLD_AI_REVIEW_WORDS
    )
    assert plan.part(review_engine.RULE_CHECK).engine == review_engine.ON_CLAUDE
    blocked_facts = review_engine.Facts(
        kind="datasheet", mcp_host=True, blocked=True, local_reasoning=False
    )
    rc = review_engine.decide("automatic", blocked_facts).part(review_engine.RULE_CHECK)
    assert (
        rc.why.startswith(claude_only.RULE_CHECK_CODE_ONLY)
        and "runs on this computer:" not in rc.why
    )


def test_httpx_is_untouched_by_this_guard():
    """The guard opens no socket of its own (socket containment keeps its own test)."""
    assert httpx.Client is reader_transport.httpx.Client


# ------------------------------------------------------------------------------------------------------------- the retired switch


def test_the_retired_switch_set_true_in_the_environment_changes_nothing(
    only, monkeypatch
):
    """LOCAL_REASONING_ENABLED=true (environment and setting): every reasoning step still refuses the local model."""
    from app import ai_task_runner, aim_review_gate
    from app.config import Settings

    monkeypatch.setenv("LOCAL_REASONING_ENABLED", "true")
    assert Settings().local_reasoning_enabled is True  # an old .env still loads
    monkeypatch.setattr(settings, "local_reasoning_enabled", True)
    assert claude_only.local_allowed() is False and claude_only.on()
    for provider in (
        rp.get_provider("reasoning", step="s1"),
        rp.claude_for_task("ollama", step="s2"),
        rp.local_provider(timeout=5.0, step="s3"),
        ai_task_runner.make_provider(),
    ):
        assert isinstance(provider, claude_host.HostProvider)
    assert not rp.local_fallback_allowed() and not aim_review_gate.local_on()
    assert isinstance(chat_model.provider(chat_model.LOCAL), rp.LocalOffProvider)
    packet = rp.Packet(prompt="Invented.", num_ctx=1024, num_predict=10, step="s4")
    with pytest.raises(rp.LocalReasoningOff):
        rp.OllamaProvider().reason(packet)
    with pytest.raises(rp.LocalReasoningOff):
        analysis.ollama_generate("Write.", "Invented passages.")
    plan = review_engine.decide(
        "local", review_engine.Facts(kind="datasheet", mcp_host=True)
    )
    assert (
        plan.refused
        and plan.part(review_engine.AI_REVIEW).engine == review_engine.NOT_RUN
    )


def test_only_the_test_suite_can_reach_the_old_local_paths():
    """The seam is False in the source; no module of the app (or a script) sets it; only tests/conftest.py does."""
    source = (BACKEND / "app" / "claude_only.py").read_text(encoding="utf-8")
    assert "\n_LOCAL_FOR_TESTS = False\n" in source
    setters = [
        p.relative_to(REPO).as_posix()
        for p in [*(BACKEND / "app").rglob("*.py"), *(REPO / "scripts").rglob("*.py")]
        if "_LOCAL_FOR_TESTS" in p.read_text(encoding="utf-8")
        and p.name != "claude_only.py"
    ]
    assert setters == []
    assert (
        "local_reasoning_enabled"
        not in source.split("def local_allowed", 1)[1]
        .split("return", 1)[1]
        .split("\n", 1)[0]
    )

"""The shared Claude MCP adapter (package 007): any feature's request answered by the Claude app connected to this computer.

Invented values only. No network, no model: a thread plays the connected app through the queue functions the MCP server uses."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import threading
import time
from pathlib import Path

import pytest

from app import chat_model, claude_host, claude_spend
from app import reasoning_provider as rp
from app.aim_review import host_queue
from app.config import settings

REPO = Path(__file__).resolve().parents[2]


def _host(root, answer, stop, seen=None, host="invented-host-model"):
    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            if seen is not None:
                seen.append({**req, "_images": host_queue.images_of(root, req)})
            host_queue.submit_answer(root, req["id"], answer(req), host)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


@pytest.fixture
def lane(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    monkeypatch.setattr(claude_spend, "_refuse_unapproved", lambda *a, **k: None)
    return tmp_path / "mcp_host"


def _packet(**kw):
    return rp.Packet(prompt="Invented question about clause 9.9.", system="Answer from the passages.", num_ctx=4096,
                     num_predict=500, step="technical_query_draft", **kw)  # fmt: skip


def test_a_free_text_request_goes_to_the_app_and_its_text_comes_back_at_no_cost(lane):
    host_queue.touch_alive(lane)
    stop, seen = threading.Event(), []
    _host(lane, lambda r: json.dumps({"text": "Invented reply [S1]."}), stop, seen)
    try:
        out = claude_host.HostProvider(
            claude_host.TECHNICAL_QUERY, root=lane, timeout=5
        ).reason(_packet())
    finally:
        stop.set()
    assert (
        out.text == "Invented reply [S1]."
        and out.provider == rp.CLAUDE
        and out.cost_usd == 0.0
    )
    assert out.model_tag.startswith("claude") and "invented-host-model" in out.model_tag
    req = seen[0]
    assert (
        req["lane"] == "task"
        and req["run_id"] == ""
        and req["answer_keys"] == ["text"]
        and '"text"' in req["instructions"]
    )
    # nothing stays on disk after the call; the usage line holds counts, never the text
    assert not list((lane / "requests").glob("*.json")) and not list(
        (lane / "answers").glob("*.json")
    )
    usage = (Path(settings.data_dir) / "logs" / "mcp-usage.jsonl").read_text()
    assert "Invented" not in usage and '"ok": true' in usage


def test_a_bare_string_answer_is_taken_and_a_structured_request_keeps_its_json(lane):
    host_queue.touch_alive(lane)
    stop = threading.Event()
    _host(
        lane,
        lambda r: (
            "plain words" if r["answer_keys"] == ["text"] else json.dumps({"kind": "x"})
        ),
        stop,
    )
    try:
        p = claude_host.HostProvider(claude_host.TECHNICAL_QUERY, root=lane, timeout=5)
        assert p.reason(_packet()).text == "plain words"
        schema = {
            "type": "object",
            "required": ["kind"],
            "properties": {"kind": {"type": "string"}},
        }
        out = p.reason(_packet(json_schema=schema))
    finally:
        stop.set()
    assert json.loads(out.text) == {"kind": "x"} and out.schema_errors == ()


def test_the_send_gate_decides_before_anything_is_written(lane, monkeypatch):
    host_queue.touch_alive(lane)

    def refuse(*a, **k):
        raise claude_spend.DocumentNotApproved("not_approved", "invented reason")

    monkeypatch.setattr(claude_spend, "_refuse_unapproved", refuse)
    with pytest.raises(claude_spend.DocumentNotApproved):
        claude_host.HostProvider(
            claude_host.TECHNICAL_QUERY, root=lane, timeout=1
        ).reason(_packet())
    assert not (lane / "requests").exists()


def test_switched_off_or_not_connected_refuses_and_writes_nothing(lane, monkeypatch):
    p = claude_host.HostProvider(claude_host.TECHNICAL_QUERY, root=lane, timeout=1)
    with pytest.raises(rp.ProviderRefused, match="not connected"):
        p.reason(_packet())
    host_queue.touch_alive(lane)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", False)
    with pytest.raises(rp.ProviderRefused, match="switched off"):
        p.reason(_packet())
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
    with pytest.raises(rp.ProviderRefused, match="switched off"):
        p.reason(_packet())
    assert not (lane / "requests").exists()
    # chat stays off by default until its own work is reviewed
    assert claude_host.lane_on(claude_host.CHAT) is False


def test_an_app_that_does_not_answer_times_out_and_the_request_is_removed(lane):
    host_queue.touch_alive(lane)
    with pytest.raises(rp.ProviderRefused, match="did not answer in time"):
        claude_host.HostProvider(
            claude_host.TECHNICAL_QUERY, root=lane, timeout=0.6
        ).reason(_packet())
    assert not list((lane / "requests").glob("*.json"))


def test_stop_ends_the_wait_and_nothing_is_shown(lane):
    host_queue.touch_alive(lane)
    cancel = threading.Event()
    cancel.set()
    shown = []
    out = claude_host.HostProvider(
        claude_host.TECHNICAL_QUERY, root=lane, timeout=5
    ).stream(_packet(), shown.append, cancel)
    assert (
        out.finish_reason == "cancelled"
        and shown == []
        and not list((lane / "requests").glob("*.json"))
    )


def test_pictures_go_with_the_request_as_png_and_are_removed_with_it(lane):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (120, 80), "white").save(buf, format="JPEG")
    jpeg = rp.PageImage(
        media_type="image/jpeg",
        data=base64.b64encode(buf.getvalue()).decode(),
        width=120,
        height=80,
    )
    host_queue.touch_alive(lane)
    stop, seen = threading.Event(), []
    _host(lane, lambda r: json.dumps({"text": "a white picture"}), stop, seen)
    try:
        out = claude_host.HostProvider(
            claude_host.TECHNICAL_QUERY, root=lane, timeout=5
        ).reason(_packet(images=(jpeg,)))
    finally:
        stop.set()
    assert (
        out.text == "a white picture"
        and len(seen[0]["_images"]) == 1
        and seen[0]["_images"][0][:8] == b"\x89PNG\r\n\x1a\n"
    )
    assert not list((lane / "images").glob("*")) if (lane / "images").exists() else True


def test_a_chat_tool_round_comes_back_as_tool_calls_and_the_final_round_as_text(
    lane, monkeypatch
):
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    host_queue.touch_alive(lane)
    tools = (
        {
            "name": "search_documents",
            "description": "Search.",
            "input_schema": {"type": "object"},
        },
    )
    answers = iter(
        [
            json.dumps(
                {
                    "text": "Looking.",
                    "tool_calls": [
                        {"name": "search_documents", "input": {"query": "invented"}},
                        {"name": "not_offered", "input": {}},
                    ],
                }
            ),
            json.dumps({"text": "Invented final answer [S1]."}),
        ]
    )
    stop, seen = threading.Event(), []
    _host(lane, lambda r: next(answers), stop, seen)
    p = claude_host.HostProvider(claude_host.CHAT, root=lane, timeout=5)
    msgs = ({"role": "user", "content": "Invented question?"},)
    try:
        first = p.reason(
            rp.Packet(
                prompt="",
                system="sys",
                num_ctx=1,
                num_predict=10,
                messages=msgs,
                tools=tools,
            )
        )
        follow = msgs + (
            {"role": "assistant", "content": list(first.content_blocks)},
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": first.content_blocks[1]["id"],
                        "content": [{"type": "text", "text": "[S1] invented passage"}],
                    }
                ],
            },
        )
        last = p.reason(
            rp.Packet(
                prompt="",
                system="sys",
                num_ctx=1,
                num_predict=10,
                messages=follow,
                tools=tools,
                tool_choice={"type": "none"},
            )
        )
    finally:
        stop.set()
    assert first.finish_reason == "tool_use" and [
        b["type"] for b in first.content_blocks
    ] == ["text", "tool_use"]
    assert first.content_blocks[1][
        "name"
    ] == "search_documents" and first.content_blocks[1]["input"] == {
        "query": "invented"
    }
    assert (
        "search_documents" in seen[0]["instructions"]
        and "tool_calls" in seen[0]["instructions"]
    )
    assert (
        last.finish_reason == "stop"
        and last.text == "Invented final answer [S1]."
        and "no tool may be called" in seen[1]["instructions"]
    )
    assert (
        "[result of call" in seen[1]["material"]
        and "invented passage" in seen[1]["material"]
    )


def test_chat_through_the_app_only_when_its_own_switch_is_on_and_the_reader_chose_claude(
    lane, monkeypatch
):
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)
    host_queue.touch_alive(lane)
    monkeypatch.setattr(settings, "chat_mcp_enabled", False)  # the way-back switch
    assert not isinstance(
        chat_model.provider(chat_model.CLAUDE), claude_host.HostProvider
    )
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    assert isinstance(chat_model.provider(chat_model.CLAUDE), claude_host.HostProvider)
    assert chat_model.claude_will_answer(
        chat_model.CLAUDE
    ) and not chat_model.claude_will_answer(chat_model.LOCAL)
    assert not isinstance(
        chat_model.provider(chat_model.LOCAL), claude_host.HostProvider
    )


def test_a_query_draft_uses_the_connected_app_only_while_its_lane_is_on(
    lane, monkeypatch
):
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)
    monkeypatch.setattr(settings, "technical_query_draft_engine", "local")
    # CLAUDE ONLY (owner, 16 Dec 2026): not connected, the lane on -> still the app's provider (it refuses at once and the reply
    # waits for the app), never the local model or the paid API
    assert isinstance(chat_model.provider(chat_model.TQ_DRAFT), claude_host.HostProvider)
    assert chat_model.provider(chat_model.TQ_DRAFT).timeout == 2 * settings.claude_host_task_timeout_seconds  # a whole reply may take longer
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", False)
    assert isinstance(
        chat_model.provider(chat_model.TQ_DRAFT), rp.OllamaProvider
    )  # the way back (lane off): the local model
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    host_queue.touch_alive(lane)
    engine = chat_model.provider(chat_model.TQ_DRAFT)
    assert isinstance(engine, claude_host.HostProvider) and isinstance(
        engine, rp.ClaudeProvider
    )
    # Chat itself is not moved by this lane
    assert not isinstance(
        chat_model.provider(chat_model.LOCAL), claude_host.HostProvider
    )
    from app.api import technical_queries as api

    assert (
        api._draft_engines()["claude"]["available"] is True
        and api._draft_engines()["claude"]["via"] == "mcp"
    )
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", False)
    assert (
        api._draft_engines()["claude"]["available"] is False
        and api.claude_draft_possible() is False
    )


def _server():
    path = REPO / "scripts" / "mcp_review_server.py"
    spec = importlib.util.spec_from_file_location("mcp_review_server_t7", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_server_hands_over_a_task_before_its_deadline_and_removes_it_after(
    tmp_path,
):
    import sqlite3

    db = sqlite3.connect(tmp_path / "rag_intelligence.sqlite")
    db.execute(
        "CREATE TABLE jobs (review_run_id TEXT, document_id TEXT, stage TEXT, state TEXT)"
    )
    db.commit()
    db.close()
    root = tmp_path / "mcp_host"
    host_queue._write_atomic(root / "requests" / "0001.json", {"id": "0001", "run_id": "", "lane": "task", "deadline": time.time() + 60,
                             "step": "technical_query_draft", "instructions": "i", "material": "", "question": "q", "answer_keys": ["text"]})  # fmt: skip
    host_queue._write_atomic(root / "requests" / "0002.json", {"id": "0002", "run_id": "", "lane": "task", "deadline": time.time() - 1,
                             "step": "technical_query_draft", "instructions": "i", "material": "", "question": "late"})  # fmt: skip
    server = _server().Server(tmp_path)
    got = server.review_next_step()
    assert (
        got["request_id"] == "0001" and not (root / "requests" / "0002.json").exists()
    )
    assert (
        server.review_submit_answer("0001", {"text": "invented"}, "m")["taken"] is True
    )


def test_a_review_answered_through_the_app_saves_its_checklist_and_a_local_one_never_does(
    monkeypatch,
):
    """Package 007: every MCP run wrote a new checklist (the found count moved between runs of one paper); now it is saved."""
    import contextlib

    from app import aim_review, aim_review_jobs
    from app.aim_review import model_socket

    seen = {}
    monkeypatch.setattr(
        aim_review, "run", lambda conn, **kw: seen.setdefault("store", kw["store"])
    )
    monkeypatch.setattr(
        aim_review_jobs, "_unloading", lambda m: contextlib.nullcontext()
    )
    from app.aim_review import parts

    monkeypatch.setattr(parts, "after_run", lambda conn, paper_id: None)

    class Host:
        engine = model_socket.CLAUDE_MCP

    class Local:
        engine = "local"

    aim_review_jobs._method(None, "j", "r", "p", frozenset(), None, Host(), False)
    assert not isinstance(seen.pop("store"), aim_review_jobs._ReadOnlyChecklists)
    aim_review_jobs._method(None, "j", "r", "p", frozenset(), None, Local(), True)
    assert isinstance(seen.pop("store"), aim_review_jobs._ReadOnlyChecklists)


def test_a_picture_too_large_is_refused_cleanly_and_old_tasks_are_swept(
    lane, monkeypatch
):
    host_queue.touch_alive(lane)
    monkeypatch.setattr(host_queue, "MAX_IMAGE_BYTES", 10)
    big = rp.PageImage(
        media_type="image/png",
        data=base64.b64encode(b"\x89PNG" + b"0" * 100).decode(),
        width=1,
        height=1,
    )
    with pytest.raises(rp.ProviderRefused, match="too large"):
        claude_host.HostProvider(
            claude_host.TECHNICAL_QUERY, root=lane, timeout=1
        ).reason(_packet(images=(big,)))
    assert (
        not list((lane / "requests").glob("*.json"))
        if (lane / "requests").exists()
        else True
    )
    host_queue._write_atomic(
        lane / "requests" / "old.json",
        {"id": "old", "lane": "task", "deadline": time.time() - 5},
    )
    host_queue._write_atomic(
        lane / "requests" / "step.json", {"id": "step", "run_id": "r1"}
    )  # a review step: not ours to sweep
    assert (
        claude_host.sweep_stale(lane) == 1
        and (lane / "requests" / "step.json").exists()
    )
    assert (
        claude_host.HostProvider(
            claude_host.TECHNICAL_QUERY, root=lane, timeout=99999
        ).timeout
        == claude_host.MAX_TIMEOUT
    )


def test_stop_in_chat_ends_a_waiting_analysis_summary_request_at_once(
    lane, monkeypatch
):
    """The Analysis Hub summary on the connected app: the chat's Stop ends the wait now (no answer ever comes here)."""
    from app import analysis, chat_stream

    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    host_queue.touch_alive(lane)
    turn = chat_stream.open_turn(owner=None, conversation_id="invented-conversation")
    token = chat_stream.bind(turn)
    threading.Timer(0.3, turn.cancel.set).start()
    started = time.monotonic()
    try:
        out = analysis.collection_claude_generate(
            "Summarize the passages.", "Invented passage [S1].", target_words=100
        )
    finally:
        chat_stream.unbind(token)
    assert out.text == "" and time.monotonic() - started < 10
    assert not list((lane / "requests").glob("*"))


def test_both_feature_switches_are_on_by_default_after_the_owner_authorization():
    from app.settings_ext import SettingsExt

    fields = SettingsExt.model_fields
    assert fields["technical_query_mcp_enabled"].default is True
    assert fields["chat_mcp_enabled"].default is True


def test_the_connected_app_is_the_chat_default_and_names_the_model_it_reported(
    lane, monkeypatch, tmp_path
):
    """Owner correction C.1 (6 Dec 2026): chat defaults to the smartest authorized engine, Claude through the connected app
    (USD 0), and names the model the app itself reported, never a configured guess. (Replaces the earlier "offered, never
    pre-selected" rule for the app lane only; the paid API lane is unchanged.)"""
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    host_queue.touch_alive(lane)
    menu = chat_model.available_models()
    claude = next(m for m in menu["models"] if m["id"] == chat_model.CLAUDE)
    assert claude["available"] is True and menu["default"] == chat_model.CLAUDE
    assert claude["via"] == "app" and claude["model"] == chat_model.APP_MODEL_UNNAMED  # nothing reported yet
    log = tmp_path / "logs" / "mcp-usage.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(
        '{"step": "x", "model": "claude (through MCP) invented-model-a"}\n'
        '{"step": "y", "code": "timeout"}\n'
        '{"step": "z", "model": "claude (through MCP) invented-model-b"}\n'
        '{"step": "w", "seconds": 1}\n'
    )
    claude = next(m for m in chat_model.available_models()["models"] if m["id"] == chat_model.CLAUDE)
    assert claude["model"] == "invented-model-b"  # the newest model the app named


def test_the_menu_survives_odd_usage_lines_and_caps_the_model_name(lane, monkeypatch, tmp_path):
    """Lines that are valid JSON but not objects, broken lines and a long name never break the Chat menu."""
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    host_queue.touch_alive(lane)
    log = tmp_path / "logs" / "mcp-usage.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text('{"model": "claude (through MCP) ' + "m" * 200 + '"}\nnull\n[]\n5\n{broken\n')
    claude = next(m for m in chat_model.available_models()["models"] if m["id"] == chat_model.CLAUDE)
    assert claude["model"] == "m" * 80


def test_a_claude_request_while_the_app_is_away_is_answered_locally_never_by_the_paid_api(lane, monkeypatch):
    """The app is chat's Claude route (switches on) but is not connected at send time, and the paid API lane is open: the
    default Claude request is answered by the local model, never silently by the paid API (review of #2143)."""
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)  # nothing touches it alive: the app is away
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(chat_model, "_gate", lambda: (None, "claude"))
    monkeypatch.setattr(chat_model.rp, "_provider_setting", lambda: chat_model.rp.PER_TASK)
    assert claude_host.lane_on(claude_host.CHAT)
    got = chat_model.provider(chat_model.CLAUDE)
    assert not isinstance(got, chat_model.rp.ClaudeProvider)
    assert chat_model.claude_will_answer(chat_model.CLAUDE) is False
    assert chat_model.unavailable_words() == chat_model.APP_AWAY_WORDS  # the real cause, not the API lane's state
    menu = chat_model.available_models()  # the menu never offers a Claude that would answer locally (review of #2143)
    claude = next(m for m in menu["models"] if m["id"] == chat_model.CLAUDE)
    assert claude["available"] is False and claude["reason"] == chat_model._APP_AWAY_PICKER
    assert menu["default"] == chat_model.LOCAL


def test_without_the_connected_app_the_chat_default_stays_local_on_the_api_lane(
    lane, monkeypatch
):
    """The paid API lane is never pre-selected unless the server's own engine is Claude (no added paid usage)."""
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)
    monkeypatch.setattr(settings, "chat_mcp_enabled", False)
    monkeypatch.setattr(chat_model, "_gate", lambda: (None, "claude"))
    monkeypatch.setattr(chat_model.rp, "_provider_setting", lambda: chat_model.rp.PER_TASK)
    menu = chat_model.available_models()
    assert next(m for m in menu["models"] if m["id"] == chat_model.CLAUDE)["via"] == "api"
    assert menu["default"] == chat_model.LOCAL

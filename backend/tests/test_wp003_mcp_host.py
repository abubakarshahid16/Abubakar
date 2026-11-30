"""Claude through MCP (owner, 30 Nov 2026): the general review's steps answered by a connected Claude app instead of the Claude API.

Invented values only. No network, no model: a thread plays the connected app through the same two functions the MCP server uses
(`host_model.next_request`, `host_model.submit_answer`)."""

from __future__ import annotations

import dataclasses
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import (
    aim_review_jobs,
    claude_approved,
    job_queue,
    review_engine,
    review_engine_general,
)
from app.aim_review import engine as method_engine
from app.aim_review import host_model, model_socket
from app.config import settings
from app.main import app
from tests.test_aim_dry_run import PAPERS, _ledger_lines, _library
from tests.test_p3_review_jobs import _user, temp_storage  # noqa: F401 - fixture

ASK = {"step": "aim_identify", "model": "m", "system": "Say what the paper is.", "cached": "Invented page text.",
       "prompt": "Answer in JSON.", "carries": {"doc_x"}, "max_tokens": 500}  # fmt: skip


def _host(root, answer, stop, seen=None, host="invented-host-model"):
    """A thread that plays the connected Claude app: asks for work, answers with `answer(request)`."""

    def loop():
        while not stop.is_set():
            req = host_model.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            if seen is not None:
                seen.append(req)
            host_model.submit_answer(root, req["id"], answer(req), host)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


@pytest.fixture
def open_gate(monkeypatch):
    monkeypatch.setattr(host_model, "gate_refusal", lambda carries: None)


def test_a_step_goes_to_the_connected_app_and_its_answer_comes_back_with_the_call_recorded(tmp_path, open_gate):
    stop, seen = threading.Event(), []
    _host(tmp_path, lambda r: json.dumps({"kind": "datasheet", "equipment_type": "invented"}), stop, seen)
    time.sleep(0.1)  # the app has asked for work: it is connected
    model = host_model.HostModel(root=tmp_path, timeout=5, run_id="run1")
    try:
        out = model.ask(**ASK)
    finally:
        stop.set()
    assert out["kind"] == "datasheet"
    req = seen[0]
    assert req["step"] == "aim_identify" and req["run_id"] == "run1"
    assert req["instructions"] == ASK["system"] and req["material"] == ASK["cached"] and req["question"] == ASK["prompt"]
    rec = model.meter.calls[0]
    assert rec.ok and rec.engine == "claude_mcp" and rec.usd == 0.0 and rec.model == "invented-host-model"
    assert "no Claude API call" in rec.note and model.meter.spent == 0.0
    # the step's material never stays on disk
    assert not list((tmp_path / "requests").glob("*.json")) and not list((tmp_path / "answers").glob("*.json"))


def test_no_connected_app_stops_the_step_at_once_and_writes_nothing(tmp_path, open_gate):
    model = host_model.HostModel(root=tmp_path, timeout=5)
    with pytest.raises(method_engine.StepFailed) as exc:
        model.ask(**ASK)
    assert "host_not_connected" in str(exc.value) and exc.value.stops_run
    assert not (tmp_path / "requests").exists()
    assert model.meter.calls[0].ok is False and model.meter.calls[0].usd == 0.0


def test_an_app_that_stops_answering_times_out_and_the_material_is_removed(tmp_path, open_gate):
    host_model.touch_alive(tmp_path)  # it asked for work once, then went away
    model = host_model.HostModel(root=tmp_path, timeout=0.3)
    with pytest.raises(method_engine.StepFailed) as exc:
        model.ask(**ASK)
    assert "host_timeout" in str(exc.value) and exc.value.stops_run
    assert not list((tmp_path / "requests").glob("*.json"))


def test_an_answer_that_is_not_the_steps_json_fails_the_step_and_raises_no_confidence(tmp_path, open_gate):
    stop = threading.Event()
    _host(tmp_path, lambda r: "I cannot answer in that form.", stop)
    time.sleep(0.1)
    model = host_model.HostModel(root=tmp_path, timeout=5)
    try:
        with pytest.raises(method_engine.StepFailed) as exc:
            model.ask(**ASK)
    finally:
        stop.set()
    assert "no_json" in str(exc.value) and model.meter.calls[0].ok is False


def test_the_apps_own_send_gate_decides_before_anything_is_written(tmp_path, monkeypatch):
    """The gate is `claude_approved.refusal`, asked for the carried documents with the run's API bar lifted in a copy only."""
    asked = {}

    def refusal():
        asked["barred"] = review_engine.claude_barred()
        asked["carried"] = claude_approved.carried()
        return ("NOT_APPROVED", "invented reason")

    monkeypatch.setattr(claude_approved, "refusal", refusal)
    host_model.touch_alive(tmp_path)
    model = host_model.HostModel(root=tmp_path, timeout=1)
    with review_engine.barring():
        with pytest.raises(method_engine.StepFailed) as exc:
            model.ask(**ASK)
        assert review_engine.claude_barred()  # the run's bar on the Claude API is still raised
    assert "gate_closed" in str(exc.value) and exc.value.stops_run
    assert asked == {"barred": False, "carried": frozenset({"doc_x"})}
    assert not (tmp_path / "requests").exists()  # nothing was written: nothing left


def test_an_answer_is_taken_only_for_a_waiting_step(tmp_path):
    assert host_model.submit_answer(tmp_path, "nope", "{}") is False
    assert host_model.submit_answer(tmp_path, "../alive", "{}") is False
    assert host_model.submit_answer(tmp_path, "", "{}") is False
    assert not (tmp_path / "answers").exists()
    assert host_model.next_request(tmp_path) is None and host_model.host_alive(tmp_path)


def test_the_plan_offers_claude_through_mcp_without_the_api_settings_and_keeps_every_paper_question():
    base = review_engine.Facts(kind="datasheet", agent_enabled=True, provider="ollama", lane_open=False, caps_ok=False,
                               paper_approved=True, books_ok=True, scored_allowed=True, kind_scored=True)  # fmt: skip
    assert review_engine_general._general_blocker(base)[0] == "CLAUDE_NOT_SET"  # the switch off: as before
    on = dataclasses.replace(base, mcp_host=True)
    assert review_engine_general._general_blocker(on) is None
    plan = review_engine_general.decide_general(review_engine.CLAUDE, on)
    assert plan.refused is None and "no Claude API cost" in plan.parts[1].why and plan.parts[1].engine == review_engine.ON_CLAUDE
    for change, code in (({"blocked": True}, "BLOCKED"), ({"paper_approved": False}, "NOT_APPROVED"),
                         ({"books_ok": False}, "BOOKS_NOT_APPROVED"), ({"agent_enabled": False}, "AI_OFF"),
                         ({"is_contract": True, "contract_yes": False}, "NEEDS_YES"), ({"scored_allowed": False}, "UNSCORED")):  # fmt: skip
        assert review_engine_general._general_blocker(dataclasses.replace(on, **change))[0] == code


def test_the_socket_names_the_adapter_and_the_switch_is_off_by_default():
    assert settings.aim_mcp_host_enabled is False
    assert model_socket.selectable(model_socket.CLAUDE_MCP)[0] is True
    assert isinstance(model_socket.model_for_run(model_socket.CLAUDE_MCP, run_id="r"), host_model.HostModel)


@pytest.fixture
def world(temp_storage, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "review_old_engine_enabled", False)
    monkeypatch.setattr(settings, "agent_review_enabled", True)
    monkeypatch.setattr(settings, "claude_approved_list_enforced", False)
    monkeypatch.setattr(settings, "claude_spend_log", settings.data_dir / "spend.jsonl")
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)  # the ONLY lane opened: provider, flags and key stay as shipped
    monkeypatch.setattr(settings, "aim_mcp_host_timeout_seconds", 20)
    ids = _library()
    return {"headers": _user("adm", ids, admin=True)}


def test_a_whole_review_runs_through_the_app_with_the_connected_app_answering_and_no_api_spend(world):
    """Plan -> start with the listed documents -> the worker's job with NO model passed in (the shipped path picks the MCP adapter)
    -> the page -> the file. The connected app is played by the method's fake model answering each step it is handed."""
    paper, _ = PAPERS["datasheet"]
    client = TestClient(app)
    plan = client.get("/api/reviews/plan", params={"submittal_document_id": paper, "engine": "claude"}, headers=world["headers"])
    assert plan.status_code == 200, plan.text
    plan = plan.json()
    assert plan["refused"] is None and plan["method"] == "general", plan.get("refused")
    shown = [d["id"] for d in plan["documents"]["leaving"]]
    started = client.post("/api/reviews/start", headers=world["headers"],
                          json={"submittal_document_id": paper, "engine": "claude", "shown_document_ids": shown})  # fmt: skip
    assert started.status_code == 200, started.text
    fake = method_engine.FakeModel(kind="datasheet", subject_key="mcp_datasheet")
    root, stop, seen = host_model.queue_dir(), threading.Event(), []

    def answer(req):  # the stand-in's answer to the step, built only from what the request itself holds
        return json.dumps(fake.fake_answer(req["step"], req["material"], req["question"]))

    _host(root, answer, stop, seen)
    time.sleep(0.1)
    worker = job_queue.worker_id()
    job_id = aim_review_jobs.claim_next(worker)
    try:
        assert aim_review_jobs.run(job_id, worker) == job_queue.DONE
    finally:
        stop.set()
    assert seen, "no step reached the connected app"
    page = client.get(f"/api/reviews/papers/{paper}/general", headers=world["headers"])
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["status"] != "stopped", (body.get("stop_reason"), [(c.get("step"), c.get("code")) for c in body.get("calls") or []], [r["step"] for r in seen])
    assert body["counts"]["points"] > 0
    calls = body.get("calls") or []
    assert calls and all(c.get("engine") == "claude_mcp" and not c.get("usd") for c in calls if c.get("model") != "code")
    # the rule books on the list shown are carried: the run's API bar must not make the engine drop them (found on the first real
    # trial, 30 Nov 2026: every book was dropped and the review ran on engineering knowledge alone)
    assert body["books"], "no rule book was carried"
    assert any(p.get("standard") for p in body["points"]), "no point rests on a held rule"
    assert _ledger_lines() == 0  # no Claude API spend line was written
    sheet = client.get(f"/api/reviews/papers/{paper}/general/sheet", headers=world["headers"])
    assert sheet.status_code == 200, sheet.text
    done = body["completeness"]  # the app's own count check: page = database = rows in the file
    assert done["ok"] and done["page"] == done["database"] == done["file_rows"] == body["counts"]["points"]
    assert sheet.content[:2] == b"PK"
    assert not list((root / "requests").glob("*.json"))  # no step's material stays on disk


# ------------------------------------------------------------------ the MCP server itself, over its real protocol (stdin / stdout)


def _rpc(data_dir, *messages):
    import subprocess
    import sys
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / "scripts" / "mcp_review_server.py"
    out = subprocess.run([sys.executable, str(script), "--data-dir", str(data_dir)], capture_output=True, text=True, timeout=60,
                         input="".join(json.dumps(m) + "\n" for m in messages))  # fmt: skip
    return [json.loads(line) for line in out.stdout.splitlines() if line.strip()]


def _call(n, name, **args):
    return {"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {"name": name, "arguments": args}}


def test_the_server_speaks_the_protocol_lists_its_tools_and_hands_a_step_over(tmp_path):
    root = tmp_path / "mcp_host"
    host_model._write_atomic(root / "requests" / "0001.json", {"id": "0001", "run_id": "r1", "step": "aim_identify",
                             "instructions": "Say what it is.", "material": "Invented text.", "question": "JSON.", "answer_keys": ["kind"]})  # fmt: skip
    got = _rpc(tmp_path,
               {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
               {"jsonrpc": "2.0", "method": "notifications/initialized"},
               {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
               _call(3, "review_next_step"),
               _call(4, "review_submit_answer", request_id="0001", answer={"kind": "datasheet"}, model="invented-model"),
               _call(5, "review_submit_answer", request_id="../alive", answer={}),
               _call(6, "verify_numbers", paper_value="25", paper_unit="bar", operator="<=", rule_value="20", rule_unit="bar"),
               _call(7, "verify_numbers", paper_value="ten", operator="<=", rule_value="20"),
               _call(8, "document_read", document_id="doc_x"),
               _call(9, "no_such_tool"))  # fmt: skip
    by_id = {m["id"]: m for m in got}
    assert len(got) == 9 and by_id[1]["result"]["serverInfo"]["name"] == "rag-intelligence-review"
    names = {t["name"] for t in by_id[2]["result"]["tools"]}
    assert {"review_next_step", "review_submit_answer", "document_read", "verify_quote", "verify_numbers", "standards_search"} <= names
    step = json.loads(by_id[3]["result"]["content"][0]["text"])
    assert step["request_id"] == "0001" and step["step"] == "aim_identify" and step["material"] == "Invented text."
    assert json.loads(by_id[4]["result"]["content"][0]["text"])["taken"] is True
    assert json.loads((root / "answers" / "0001.json").read_text())["host_model"] == "invented-model"
    assert by_id[5]["result"]["isError"] is True  # a path trick is no waiting step
    assert json.loads(by_id[6]["result"]["content"][0]["text"])["result"] == "fail"  # code compared: 25 bar is above 20 bar
    assert json.loads(by_id[7]["result"]["content"][0]["text"])["result"] == "cannot"  # not a number: never Pass or Fail
    refused = by_id[8]["result"]
    assert refused["isError"] is True and "Invented" not in json.dumps(refused)  # no database here: refused, no text
    assert "error" in by_id[9]
    assert host_model.host_alive(root)  # asking for work marked the app as connected

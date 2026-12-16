"""CLAUDE-ONLY REASONING (owner requirement, 16 Dec 2026: "Claude-only reasoning is now an explicit owner requirement across the entire
application, not just TQ/CFC.").

Every AI reasoning step runs on the Claude app connected to this computer; when the app is away the work waits, says so and goes on
when it is back; the local model never answers in its place; Local only is refused before the start; the way back
LOCAL_REASONING_ENABLED restores the old paths. Invented values only. No network, no model: a thread plays the connected app through
the queue functions the MCP server uses."""

from __future__ import annotations

import json
import threading
import time

import pytest

from app import (
    ai_review_pass,
    ai_task_runner,
    aim_review_gate,
    analysis,
    chat_model,
    claude_app_lane,
    claude_connection,
    claude_host,
    claude_only,
    claude_spend,
    comparison,
    crs_wording,
    datasheet_ai,
    review_engine,
)
from app import reasoning_provider as rp
from app.aim_review import host_model, host_queue
from app.config import Settings, settings

SCHEMA = {
    "type": "object",
    "required": ["items"],
    "properties": {"items": {"type": "array"}},
}
#: How the connected app really writes: a sentence, a fenced JSON block, a closing line.
APP_STYLE = (
    "Here is my reading of the invented clause.\n```json\n"
    '{"items": [{"field": "design pressure", "value": "9.9 bar"}]}\n```\nThat is all I found.'
)


def _host(root, answer, stop, seen=None):
    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            if seen is not None:
                seen.append(req)
            host_queue.submit_answer(
                root, req["id"], answer(req), "invented-host-model"
            )

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


@pytest.fixture
def only(monkeypatch, tmp_path):
    """Claude-only reasoning on (the production default), the MCP lane on, the send gate stubbed (its own tests prove it)."""
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "local_reasoning_enabled", False)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(claude_spend, "_refuse_unapproved", lambda *a, **k: None)
    monkeypatch.setattr(claude_only, "POLL_SECONDS", 0.05)

    def no_local(*_a, **_k):
        raise AssertionError("the local model was asked to reason")

    monkeypatch.setattr(rp.OllamaProvider, "reason", no_local)
    return tmp_path / "mcp_host"


def _packet(**kw):
    return rp.Packet(prompt="Invented clause 9.9 of an invented paper.", system="Read it.", num_ctx=4096, num_predict=400,
                     step="invented-step", **kw)  # fmt: skip


def test_the_production_default_is_claude_only():
    assert Settings.model_fields["local_reasoning_enabled"].default is False


def test_every_provider_factory_gives_the_connected_app(only):
    for provider in (
        rp.get_provider("reasoning", step="s1"),
        rp.get_provider("labelling", step="s2"),
        rp.claude_for_task(
            "ollama", step="s3"
        ),  # whatever the step's own engine setting says
        rp.claude_for_task(None, step="s4"),
        rp.local_provider(timeout=5.0, step="s5"),
        ai_task_runner.make_provider(),
    ):
        assert (
            isinstance(provider, claude_host.HostProvider)
            and provider.feature == claude_host.REASONING
        )
        assert provider.waits and not provider.interactive
    assert not rp.local_fallback_allowed()


def test_the_way_back_restores_the_local_engine(only, monkeypatch):
    monkeypatch.setattr(settings, "local_reasoning_enabled", True)
    assert isinstance(rp.get_provider("reasoning"), rp.OllamaProvider)
    assert isinstance(rp.local_provider(timeout=5.0), rp.OllamaProvider)
    assert rp.claude_for_task("ollama") is None
    assert rp.local_fallback_allowed() and aim_review_gate.local_on()


def test_app_style_text_is_read_as_the_step_json(only):
    """REVIEW.md rule: a sentence, a fenced JSON block and a closing line come back as the step's JSON object."""
    assert host_model.parse_json(APP_STYLE, frozenset({"items"})) == {
        "items": [{"field": "design pressure", "value": "9.9 bar"}]
    }
    host_queue.touch_alive(only)
    stop, seen = threading.Event(), []
    _host(only, lambda r: APP_STYLE, stop, seen)
    try:
        out = rp.get_provider("reasoning", step="invented-step").reason(
            _packet(json_schema=SCHEMA)
        )
    finally:
        stop.set()
    assert json.loads(out.text) == {
        "items": [{"field": "design pressure", "value": "9.9 bar"}]
    }
    assert out.schema_errors == () and out.provider == rp.CLAUDE and out.cost_usd == 0.0
    assert (
        seen[0]["answer_keys"] == ["items"]
        and seen[0]["feature"] == claude_host.REASONING
    )
    # nothing of the request stays on disk
    assert not list((only / "requests").glob("*.json")) and not list(
        (only / "answers").glob("*.json")
    )


def test_a_free_text_step_keeps_its_words(only):
    host_queue.touch_alive(only)
    stop = threading.Event()
    _host(only, lambda r: json.dumps({"text": "Invented wording of one row."}), stop)
    try:
        out = rp.local_provider(step="invented-step").reason(_packet())
    finally:
        stop.set()
    assert out.text == "Invented wording of one row."


def _wait_for(cond, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_the_app_away_the_step_waits_says_so_and_goes_on_when_it_is_back(only):
    result: dict = {}

    def ask():
        result["out"] = rp.get_provider("reasoning", step="invented-step").reason(
            _packet()
        )

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    assert _wait_for(lambda: len(claude_only.waiting_now(only)) == 1), (
        "the step did not say it waits"
    )
    shown = claude_connection.state_of(only.parent)
    assert shown["waiting"] == 1 and shown["waiting_words"].startswith(
        "Waiting for the Claude app"
    )
    assert "Invented" not in json.dumps(
        shown
    )  # step names and counts only, never document text
    assert "out" not in result  # still waiting: nothing was answered by anything else
    stop = threading.Event()
    _host(
        only, lambda r: json.dumps({"text": "Answered after the app came back."}), stop
    )  # the app asks for work again
    try:
        worker.join(timeout=10)
    finally:
        stop.set()
    assert result["out"].text == "Answered after the app came back."
    assert (
        claude_only.waiting_now(only) == []
        and claude_connection.state_of(only.parent)["waiting_words"] is None
    )


def test_a_wait_that_ends_without_the_app_is_a_plain_refusal_never_a_local_answer(
    only, monkeypatch
):
    monkeypatch.setattr(claude_only, "WAIT_LIMIT_SECONDS", 0.2)
    with pytest.raises(
        claude_host.HostRefused,
        match="waited 1 min for the Claude app; it did not connect",
    ):
        rp.get_provider("reasoning", step="invented-step").reason(_packet())
    assert claude_only.waiting_now(only) == []
    assert (
        claude_only.gave_up_words(12 * 3600.0)
        == "waited 12 h for the Claude app; it did not connect"
    )


def test_a_review_step_that_waited_its_whole_limit_says_so(only, monkeypatch):
    monkeypatch.setattr(claude_only, "WAIT_LIMIT_SECONDS", 0.2)
    monkeypatch.setattr(host_model, "gate_refusal", lambda carries: None)
    model = host_model.HostModel(root=only, timeout=5)
    with pytest.raises(
        host_model.StepFailed,
        match=r"stop host_not_connected \(waited 1 min for the Claude app; it did not",
    ):
        model.ask(step="aim_identify", model="x", system="Name the paper.", cached=None, prompt="Invented paper.",
                  carries=set(), max_tokens=100)  # fmt: skip


def test_chat_waits_for_the_app_says_so_and_goes_on(only, monkeypatch):
    """Owner: wait and say so. A chat request (and the Analysis Hub summary, the same lane) waits for the app instead of a refusal."""
    from app import chat_stream

    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    turn = chat_stream.open_turn(
        owner="user-invented-1", conversation_id="conv-invented"
    )
    result: dict = {}

    def ask():
        token = chat_stream.bind(turn)
        try:
            result["out"] = claude_host.HostProvider(
                claude_host.CHAT, step="chat", root=only
            ).reason(_packet())
        finally:
            chat_stream.unbind(token)

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    assert _wait_for(lambda: len(claude_only.waiting_now(only)) == 1), (
        "the chat did not wait"
    )
    stop = threading.Event()
    _host(only, lambda r: '{"text": "Answered once the app was back."}', stop)
    try:
        worker.join(timeout=10)
    finally:
        stop.set()
    assert result["out"].text == "Answered once the app was back."
    labels = []
    while not turn.events.empty():
        _kind, body = turn.events.get_nowait()
        labels.append(body.get("label") if isinstance(body, dict) else None)
    assert claude_only.WAITING_WORDS in labels


def test_a_chat_wait_ends_with_its_stop(only, monkeypatch):
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(claude_host.HostRefused):
        claude_host.HostProvider(claude_host.CHAT, step="chat", root=only).reason(
            _packet(), cancel=cancel
        )


def test_a_review_and_a_person_see_their_place_in_line(only):
    (only / "requests").mkdir(parents=True, exist_ok=True)
    now = int(time.time() * 1000)
    me = claude_host._tag("user-invented-2")
    _ask(only, f"{now:013d}-0001-q1", "other")
    _ask(only, f"{now + 1:013d}-0001-q2", me)
    host_queue._write_atomic(
        only / "requests" / f"{now + 2:013d}-0001-r1.json",
        {"id": "r1", "run_id": "run-invented-9"},
    )
    assert host_queue.place_of(only, person=me) == 1
    assert host_queue.place_of(only, run_id="run-invented-9") == 2
    state = claude_connection.state_of(only.parent, run_id="run-invented-9")
    assert (
        state["place_words"]
        == "Claude app: 2 requests ahead of this review's next step."
    )
    assert claude_connection.state_of(only.parent, user_id="user-invented-2")[
        "place_words"
    ] == ("Claude app: 1 request ahead of your question.")


def test_a_stop_ends_the_wait(only):
    cancel = threading.Event()
    cancel.set()
    t0 = time.time()
    with pytest.raises(claude_host.HostRefused):
        rp.get_provider("reasoning", step="invented-step").reason(
            _packet(), cancel=cancel
        )
    assert time.time() - t0 < 2.0


def test_the_lane_switched_off_is_said_plainly(only, monkeypatch):
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", False)
    with pytest.raises(claude_host.HostRefused, match="switched off"):
        rp.get_provider("reasoning", step="invented-step").reason(_packet())


def test_the_general_review_step_waits_for_the_app_and_goes_on(only, monkeypatch):
    monkeypatch.setattr(host_model, "gate_refusal", lambda carries: None)
    model = host_model.HostModel(root=only, timeout=5)
    result: dict = {}

    def ask():
        result["out"] = model.ask(step="aim_identify", model="x", system="Name the paper.", cached=None,
                                  prompt="Invented paper.", carries=set(), max_tokens=100)  # fmt: skip

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    assert _wait_for(lambda: len(claude_only.waiting_now(only)) == 1), (
        "the review step did not wait"
    )
    stop = threading.Event()
    _host(
        only,
        lambda r: (
            'The paper is a datasheet.\n```json\n{"kind": "datasheet"}\n```\nDone.'
        ),
        stop,
    )
    try:
        worker.join(timeout=10)
    finally:
        stop.set()
    assert result["out"] == {"kind": "datasheet"}


def test_the_general_review_step_with_the_way_back_on_stops_at_once_as_before(
    only, monkeypatch
):
    monkeypatch.setattr(settings, "local_reasoning_enabled", True)
    monkeypatch.setattr(host_model, "gate_refusal", lambda carries: None)
    model = host_model.HostModel(root=only, timeout=5)
    with pytest.raises(Exception, match="host_not_connected"):
        model.ask(
            step="aim_identify",
            model="x",
            system="s",
            cached=None,
            prompt="p",
            carries=set(),
            max_tokens=10,
        )


def test_chat_a_local_choice_is_refused_never_sent_and_other_choices_go_to_the_app(
    only,
):
    local = chat_model.provider(chat_model.LOCAL)
    assert isinstance(local, rp.LocalOffProvider)
    with pytest.raises(rp.LocalReasoningOff) as refused:
        local.reason(_packet())
    assert rp.refused_words(refused.value) == claude_only.LOCAL_OFF_WORDS
    for pref in (None, "auto", chat_model.CLAUDE):
        engine = chat_model.provider(pref)
        assert (
            isinstance(engine, claude_host.HostProvider)
            and engine.feature == claude_host.CHAT
        )
    assert not isinstance(
        chat_model.provider(chat_model.TQ_DRAFT), rp.LocalOffProvider
    )  # the query lane is its own


def test_local_only_is_refused_before_the_start_labelled_the_way_back(
    only, monkeypatch
):
    assert not aim_review_gate.local_on()
    assert aim_review_gate.local_off_words() == claude_only.LOCAL_CHOICE_OFF_WORDS
    # the general review (the production method)
    monkeypatch.setattr(settings, "review_old_engine_enabled", False)
    plan = review_engine.decide(
        "local",
        review_engine.Facts(kind="datasheet", local_enabled=aim_review_gate.local_on()),
    )
    assert plan.refused == claude_only.LOCAL_CHOICE_OFF_WORDS and not plan.runs
    # the old method (its way back)
    monkeypatch.setattr(settings, "review_old_engine_enabled", True)
    plan = review_engine.decide("local", review_engine.Facts(kind="datasheet"))
    assert (
        plan.refused == claude_only.LOCAL_CHOICE_OFF_WORDS
        and plan.refused_code == "LOCAL_REASONING_OFF"
    )


def test_the_old_rule_check_goes_to_the_app_without_api_settings(only, monkeypatch):
    monkeypatch.setattr(settings, "review_old_engine_enabled", True)
    plan = review_engine.decide(
        "automatic",
        review_engine.Facts(kind="datasheet", mcp_host=True, paper_approved=True),
    )
    rc = plan.part(review_engine.RULE_CHECK)
    assert rc.engine == review_engine.ON_CLAUDE and "Claude app" in rc.why


def test_no_step_falls_back_to_the_local_model(only):
    assert (
        crs_wording._local_after_a_failed_cloud_call(
            rp.ClaudeProvider("m"), RuntimeError("x")
        )
        is None
    )
    provider, note = ai_review_pass._provider()
    assert isinstance(provider, claude_host.HostProvider) and note is None


def test_direct_local_generation_is_refused_before_any_model_call(only, monkeypatch):
    from app import model_transport

    def no_socket(*_a, **_k):
        raise AssertionError("the local model was called")

    monkeypatch.setattr(model_transport, "post_json", no_socket)
    with pytest.raises(rp.LocalReasoningOff):
        analysis.ollama_generate("Write.", "Invented passages.")
    with pytest.raises(rp.LocalReasoningOff):
        analysis.collection_generate("Write.", "Invented passages.", target_words=100)


def test_the_datasheet_reader_and_the_matcher_ask_the_app(only, monkeypatch):
    call, why = datasheet_ai.model_call_for("ollama")
    assert why is None and call.engine == datasheet_ai.CLAUDE
    asked = []
    monkeypatch.setattr(
        "app.match_claude.ask_app_for_a_pair",
        lambda prompt: asked.append(prompt) or (None, "invented"),
    )
    assert comparison._ask_model_once(
        {"requirement_text": "Invented 9.9 bar."}, []
    ) == (None, "invented")
    assert asked


def test_an_app_refusal_does_not_suggest_the_local_ai(only, monkeypatch):
    assert "AI on this computer" not in claude_app_lane.not_allowed_words()
    monkeypatch.setattr(settings, "local_reasoning_enabled", True)
    assert claude_app_lane.not_allowed_words() == claude_app_lane.NOT_ALLOWED_WORDS


# ---------------------------------------------------------------- chat on the app: fair per person, a place shown


def _ask(root, rid, person=""):
    host_queue._write_atomic(
        root / "requests" / f"{rid}.json",
        {
            "id": rid,
            "lane": "task",
            "priority": host_queue.PRIORITY_INTERACTIVE,
            **({"person": person} if person else {}),
        },
    )


def test_one_person_asking_many_questions_never_holds_another_back(tmp_path):
    (tmp_path / "requests").mkdir()
    now = int(time.time() * 1000)
    for n, (person, rid) in enumerate(
        [("aaa", "a1"), ("aaa", "a2"), ("aaa", "a3"), ("bbb", "b1"), ("ccc", "c1")]
    ):
        _ask(tmp_path, f"{now + n:013d}-0001-{rid}", person)
    ids = host_queue.pending(tmp_path)
    assert [i.rsplit("-", 1)[1] for i in ids] == [
        "a1",
        "b1",
        "c1",
        "a2",
        "a3",
    ]  # first questions first, then second ones
    assert host_queue.ahead_of(tmp_path, ids[2]) == 2  # c1: two questions ahead of it
    host_queue.mark_handed(
        tmp_path, ids[0]
    )  # a1 handed over: being answered, still ahead of the others
    assert (
        host_queue.ahead_of(tmp_path, ids[0]) is None
        and host_queue.ahead_of(tmp_path, ids[2]) == 2
    )


def test_requests_without_a_person_keep_their_order(tmp_path):
    (tmp_path / "requests").mkdir()
    now = int(time.time() * 1000)
    for n in range(3):
        _ask(tmp_path, f"{now + n:013d}-0001-r{n}")
    assert [i.rsplit("-", 1)[1] for i in host_queue.pending(tmp_path)] == [
        "r0",
        "r1",
        "r2",
    ]


def test_the_place_is_said_in_plain_words_and_the_person_is_a_hash():
    assert (
        claude_host.place_words(1)
        == "Waiting for the Claude app: 1 question ahead of yours"
    )
    assert (
        claude_host.place_words(3)
        == "Waiting for the Claude app: 3 questions ahead of yours"
    )
    with claude_host.asking_person("user-invented-7"):
        tag = claude_host._person()
    assert tag and "invented" not in tag and len(tag) == 12
    assert claude_host._person() == ""


# ---------------------------------------------------------------- round 3: the gate after a wait, the run's place, Stop during a wait


def _gate_closes_while_waiting(monkeypatch, why: str):
    """The send gate passes at first; while the step waits for the app a block-list entry (or a revoked grant) closes it."""
    closed = threading.Event()

    def gate(*_a, **_k):
        if closed.is_set():
            raise claude_spend.DocumentNotApproved("not_approved", why)

    monkeypatch.setattr(claude_spend, "_refuse_unapproved", gate)
    return closed


@pytest.mark.parametrize(
    "why", ["a block-list entry was added", "the person's grant was revoked"]
)
def test_the_gate_is_asked_again_after_the_wait_and_nothing_is_written(
    only, monkeypatch, why
):
    closed = _gate_closes_while_waiting(monkeypatch, why)
    result: dict = {}

    def ask():
        try:
            rp.get_provider("reasoning", step="invented-step").reason(_packet())
        except Exception as exc:  # noqa: BLE001 - the test reads which refusal came
            result["exc"] = exc

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    assert _wait_for(lambda: len(claude_only.waiting_now(only)) == 1), (
        "the step did not wait"
    )
    closed.set()  # while it waits
    stop, seen = threading.Event(), []
    _host(only, lambda r: "{}", stop, seen)
    try:
        worker.join(timeout=10)
    finally:
        stop.set()
    assert isinstance(result.get("exc"), claude_spend.DocumentNotApproved), result
    assert seen == [] and not list((only / "requests").glob("*.json"))


def test_a_review_step_asks_the_gate_again_after_the_wait(only, monkeypatch):
    closed = threading.Event()
    monkeypatch.setattr(
        host_model,
        "gate_refusal",
        lambda carries: "blocked" if closed.is_set() else None,
    )
    model = host_model.HostModel(root=only, timeout=5)
    result: dict = {}

    def ask():
        try:
            model.ask(step="aim_identify", model="x", system="Name the paper.", cached=None, prompt="Invented paper.",
                      carries={"doc_x"}, max_tokens=100)  # fmt: skip
        except host_model.StepFailed as exc:
            result["exc"] = exc

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    assert _wait_for(lambda: len(claude_only.waiting_now(only)) == 1), (
        "the review step did not wait"
    )
    closed.set()
    stop, seen = threading.Event(), []
    _host(only, lambda r: '{"kind": "datasheet"}', stop, seen)
    try:
        worker.join(timeout=10)
    finally:
        stop.set()
    assert "gate_closed" in str(result.get("exc")) and seen == []
    assert not list((only / "requests").glob("*.json"))


def test_stop_pressed_during_a_chat_wait_ends_it_and_leaves_nothing(only, monkeypatch):
    """Review B of #2298: the Stop of a chat (or Analysis Hub) turn, pressed AFTER the wait began, ends the wait within seconds; no
    request file is left; the answer says it was stopped."""
    from app import chat_stream

    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    turn = chat_stream.open_turn(
        owner="user-invented-3", conversation_id="conv-invented-3"
    )
    result: dict = {}

    def ask():
        token = chat_stream.bind(turn)
        try:
            result["out"] = claude_host.HostProvider(
                claude_host.CHAT, step="chat", root=only
            ).reason(_packet())
        except Exception as exc:  # noqa: BLE001 - the test reads how it ended
            result["exc"] = exc
        finally:
            chat_stream.unbind(token)

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    assert _wait_for(lambda: len(claude_only.waiting_now(only)) == 1), (
        "the chat did not wait"
    )
    t0 = time.time()
    turn.cancel.set()  # Stop, after the wait began
    worker.join(timeout=5)
    assert not worker.is_alive() and time.time() - t0 < 5.0
    assert (
        not list((only / "requests").glob("*.json"))
        and claude_only.waiting_now(only) == []
    )
    out = result.get("out")
    assert (out is not None and out.finish_reason == "cancelled") or isinstance(
        result.get("exc"), claude_host.HostRefused
    )

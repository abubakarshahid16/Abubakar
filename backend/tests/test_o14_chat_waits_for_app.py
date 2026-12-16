"""A chat question while a review runs on the connected Claude app (live acceptance of 16 Dec 2026: every chat loss came from
answers that never reached the app). Invented values only; no network, no model: a thread plays the connected app through the
queue functions the MCP server uses; its answers go through the lane's real reader (an answer that is one ```json fence and nothing
else is read as the object; words around a fence are shown whole, never mined for an object).

  W1 a chat request is handed to the app before a review step that waits (the review waits one step); a background task is not;
  W2 an app working on a long step is "busy", never "not connected"; Disconnect and a step given up are still told as away;
  W3 a review step waiting no longer sends a chat question to the normal search: the app answers it, and the wait is shown;
  W4 only past its bound does the chat fall back, and then the notice says the app did not write the answer;
  W5 a source longer than one prompt, and a batch of long sources, are read in parts: the collection summary reads every document.
"""

from __future__ import annotations

import json
import re
import threading
import time

import pytest

from app import (
    analysis,
    chat_agentic,
    chat_model,
    chat_stream,
    claude_host,
    claude_spend,
    db,
    synthesis,
)
from app import reasoning_provider as rp
from app.aim_review import host_queue
from app.config import settings

APP_STYLE = "```json\n{json}\n```"


@pytest.fixture
def lane(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "aim_mcp_host_enabled", True)
    monkeypatch.setattr(settings, "chat_mcp_enabled", True)
    monkeypatch.setattr(settings, "technical_query_mcp_enabled", True)
    monkeypatch.setattr(claude_spend, "_refuse_unapproved", lambda *a, **k: None)
    root = tmp_path / "mcp_host"
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: root)
    host_queue.touch_alive(root)
    host_queue.touch_heartbeat(root)  # the MCP server's process runs
    # the invented ids below begin with tiny moments (1970): never "waited YIELD_SECONDS" unless a test says so
    monkeypatch.setattr(host_queue, "YIELD_SECONDS", 10**12)
    return root


def _review_step(root, rid="0000000000001-0001-aaaaaaaa"):
    host_queue._write_atomic(
        root / "requests" / f"{rid}.json",
        {"id": rid, "run_id": "run-inv", "step": "judge"},
    )
    return rid


def _packet(**kw):
    return rp.Packet(prompt="Invented question about clause 9.9.", system="Answer from the passages.", num_ctx=4096,
                     num_predict=500, step="chat", **kw)  # fmt: skip


def _app(root, answer, stop, handed):
    """The connected app: takes the next request, answers it app-style, records the order it was handed requests in."""

    def loop():
        while not stop.is_set():
            req = host_queue.next_request(root)
            if req is None:
                time.sleep(0.02)
                continue
            handed.append(req)
            if req.get(
                "run_id"
            ):  # a review step: the app works on it a while, then answers it
                time.sleep(0.2)
            host_queue.submit_answer(
                root, req["id"], answer(req), "invented-host-model"
            )
            if req.get("run_id"):
                (root / "requests" / f"{req['id']}.json").unlink(
                    missing_ok=True
                )  # the review reads it and removes it

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def test_w1_a_chat_request_is_handed_over_before_a_waiting_review_step_and_a_background_task_is_not(
    lane,
):
    review = _review_step(lane)
    host_queue._write_atomic(
        lane / "requests" / "0000000000002-0001-bbbbbbbb.json",
        {
            "id": "0000000000002-0001-bbbbbbbb",
            "lane": "task",
            "deadline": time.time() + 60,
        },
    )
    host_queue._write_atomic(lane / "requests" / "0000000000003-0001-cccccccc.json",
                             {"id": "0000000000003-0001-cccccccc", "lane": "task", "deadline": time.time() + 60,
                              "priority": host_queue.PRIORITY_INTERACTIVE})  # fmt: skip
    assert host_queue.pending(lane) == [
        "0000000000003-0001-cccccccc",
        review,
        "0000000000002-0001-bbbbbbbb",
    ]
    assert host_queue.pending(lane, "run-inv") == [
        review
    ]  # a review's own steps are still its own, oldest first
    assert host_queue.next_request(lane)["id"] == "0000000000003-0001-cccccccc"
    assert claude_host.HostProvider(claude_host.CHAT).interactive
    assert not claude_host.HostProvider(
        claude_host.CHAT, interactive=False
    ).interactive  # the contract sweep (a background job)
    assert not claude_host.HostProvider(claude_host.TECHNICAL_QUERY).interactive


def test_w2_busy_is_never_reported_as_not_connected(lane):
    old = time.time() - host_queue.ALIVE_SECONDS - 60
    (lane / "alive").write_text(
        str(old), encoding="utf-8"
    )  # the app last asked for work long ago ...
    assert claude_host.state(claude_host.CHAT) == "not_connected"
    rid = _review_step(lane)
    host_queue.mark_handed(lane, rid)  # ... because it is working on a long review step
    assert host_queue.host_alive(lane) and claude_host.ready(claude_host.CHAT) == (
        True,
        None,
    )
    assert (
        claude_host.state(claude_host.CHAT) == "busy" and not chat_agentic._app_away()
    )
    later = time.time() + host_queue.WORKING_SECONDS + 1
    assert not host_queue.host_alive(
        lane, now=later
    )  # a step held past its own limit: the app is away
    (lane / "disconnect").write_text("", encoding="utf-8")
    assert not host_queue.host_alive(
        lane
    )  # Disconnect pressed: away, whatever it was handed
    (lane / "disconnect").unlink()
    # the app dies mid-step: its MCP server ends with it and the heartbeat stops; "not connected" within ALIVE_SECONDS, never busy
    crash = time.time() + host_queue.ALIVE_SECONDS + 1
    assert (
        not host_queue.host_alive(lane, now=crash)
        and host_queue.working(lane, now=crash) is None
    )
    (lane / "heartbeat").write_text(
        str(time.time() - host_queue.ALIVE_SECONDS - 1), encoding="utf-8"
    )
    assert claude_host.state(claude_host.CHAT) == "not_connected"
    host_queue.touch_heartbeat(lane)
    (lane / "requests" / f"{rid}.json").unlink()
    assert (
        host_queue.working(lane) is None
        and not (lane / "handed" / f"{rid}.json").exists()
    )  # the marker goes with its step


def test_w3_a_review_step_waiting_no_longer_sends_the_question_to_the_normal_search(
    lane,
):
    review = _review_step(lane)
    rid = "0000000000000-0001-dddddddd"
    host_queue.mark_handed(lane, rid)  # the app is in the middle of another review step
    host_queue._write_atomic(
        lane / "requests" / f"{rid}.json",
        {"id": rid, "run_id": "run-inv", "step": "judge"},
    )
    stop, handed = threading.Event(), []
    turn = chat_stream.Turn(id="t-inv", owner=None, conversation_id="c-inv")
    token = chat_stream.bind(turn)

    def answer(req):
        return (
            APP_STYLE.replace(
                "{json}", json.dumps({"text": "The seal is a double seal [S1]."})
            )
            if req.get("lane")
            else "{}"
        )

    def finish_that_step():  # it finishes that step (the review reads its answer and removes it), then asks for the next one
        host_queue.submit_answer(lane, rid, "{}", "")
        (lane / "requests" / f"{rid}.json").unlink()
        _app(lane, answer, stop, handed)

    released = threading.Timer(0.4, finish_that_step)
    released.start()
    try:
        out = claude_host.HostProvider(
            claude_host.CHAT, step="chat", root=lane, timeout=10
        ).reason(_packet())
    finally:
        stop.set()
        chat_stream.unbind(token)
        released.cancel()
    # ... and the chat question is the next one it is handed, before the review step that waited longer
    assert (
        handed[0]["lane"] == "task"
        and handed[0]["priority"] == host_queue.PRIORITY_INTERACTIVE
        and review != handed[0]["id"]
    )
    assert (
        out.text == "The seal is a double seal [S1]." and out.provider == rp.CLAUDE
    )  # read through the lane's real reader
    steps = []
    while not turn.events.empty():
        steps.append(turn.events.get_nowait())
    assert (
        "step",
        {"label": claude_host.WAITING_WORDS, "count": None, "done": False},
    ) in steps  # the wait was shown


PROSE_AND_EXAMPLE = 'Here is the payload you asked for:\n```json\n{"text": "hello", "id": 1}\n```\nUse it with the form.'
TWO_FENCES = (
    'Run this:\n```python\nprint("x")\n```\nThen:\n```json\n{"text": "hi"}\n```'
)


def test_w3b_only_a_reply_that_is_one_json_fence_is_read_as_the_object_anything_else_is_shown_whole():
    for reply in (PROSE_AND_EXAMPLE, TWO_FENCES, 'Words.\n```json\n{"text": "inner"}\n```',
                  '```json\n{"text": "a"}\n```\n```json\n{"text": "b"}\n```'):  # fmt: skip
        assert (
            claude_host._answer_text(reply, False) == reply.strip()
        )  # the full reply, as before #2281
        assert claude_host.tool_answer(reply, [{"name": "search_library"}]) == (
            reply.strip(),
            [],
        )
    assert (
        claude_host._answer_text('```json\n{"text": "hi", "id": 1}\n```', False) != "hi"
    )  # a key the lane does not ask for
    assert (
        claude_host._answer_text(
            '```json\n{"text": "The seal is double [S1]."}\n```', False
        )
        == "The seal is double [S1]."
    )
    raw = APP_STYLE.replace(
        "{json}",
        json.dumps(
            {
                "text": "",
                "tool_calls": [{"name": "search_library", "input": {"query": "seal"}}],
            }
        ),
    )
    assert claude_host.tool_answer(raw, [{"name": "search_library"}]) == (
        "",
        [{"name": "search_library", "input": {"query": "seal"}}],
    )
    assert claude_host.tool_answer("A plain answer in words.", ()) == (
        "A plain answer in words.",
        [],
    )
    assert claude_host._answer_text('"a bare string"', False) == "a bare string"


@pytest.mark.parametrize("reply,shown", [
    (PROSE_AND_EXAMPLE, PROSE_AND_EXAMPLE), (TWO_FENCES, TWO_FENCES),
    # a technical query's draft is never decoded from a fence, even a whole-reply one (#2275: read as the raw text it is)
    ('```json\n{"text": "Clause 9.9 applies [S1]."}\n```', '```json\n{"text": "Clause 9.9 applies [S1]."}\n```'),
])  # fmt: skip
def test_w3c_a_technical_query_draft_through_the_app_is_never_decoded(
    lane, reply, shown
):
    stop, handed = threading.Event(), []
    _app(lane, lambda req: reply, stop, handed)
    try:
        out = claude_host.HostProvider(
            claude_host.TECHNICAL_QUERY, root=lane, timeout=5
        ).reason(_packet())
    finally:
        stop.set()
    assert (
        out.text == shown.strip() and handed[0].get("priority") is None
    )  # a query draft keeps its turn


def test_w4_past_its_bound_the_chat_falls_back_and_says_the_app_did_not_write_it(lane):
    review = _review_step(lane)  # nobody answers: the app is stuck on something else
    with pytest.raises(claude_host.HostRefused) as refused:
        claude_host.HostProvider(
            claude_host.CHAT, step="chat", root=lane, timeout=0.6
        ).reason(_packet())
    words = chat_model.fallback_words(refused.value)
    assert "busy" in words and "not connected" not in words
    for notice in (
        chat_agentic.TIMED_OUT,
        chat_agentic.NOT_REACHED,
        chat_agentic.BUSY,
        chat_agentic.NOT_CONNECTED,
    ):
        assert (
            notice.endswith(chat_agentic.WITHOUT_APP)
            and "Answered without the Claude app" in notice
        )
    assert [p.stem for p in (lane / "requests").glob("*.json")] == [
        review
    ]  # the chat's own request did not stay on disk


# ------------------------------------------------------------------ W5: a long source never stops the collection summary


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "w5.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def _put(doc_id: str, texts: list[str]) -> None:
    conn = db.connect()
    with conn:
        conn.execute(
            """INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, uploaded_at, status, chunk_count_total, page_count)
               VALUES (?, ?, ?, 1, ?, '2026-12-01T00:00:00Z', 'ready', ?, ?)""",
            (doc_id, f"{doc_id}.pdf", doc_id, f"{doc_id}.pdf", len(texts), len(texts)),
        )
        for n, text in enumerate(texts):
            conn.execute(
                """INSERT INTO page_ledger (document_id, page_no, native_status, ocr_status, index_status, updated_at)
                   VALUES (?, ?, 'text', 'not_required', 'retrievable', '2026-12-01')""",
                (doc_id, n + 1),
            )
            conn.execute(
                """INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 10, ?)""",
                (f"{doc_id}-{n}", doc_id, f"{doc_id}.pdf", n, n + 1, n + 1, text, f"h-{doc_id}-{n}"))  # fmt: skip


class _FakeClaude(rp.ClaudeProvider):
    def __init__(self):  # no key, no network: the writer below answers
        pass


def _cite_all(system: str, prompt: str) -> synthesis.Generation:
    markers = re.findall(r"(\[S\d+\]) \(", prompt)
    return synthesis.Generation(
        "Inspection is scheduled " + " ".join(markers) + ".",
        truncated=False,
        model="claude (test)",
    )


@pytest.mark.parametrize("on_claude", [True, False])
def test_w5_a_source_longer_than_one_prompt_is_read_in_parts_and_every_document_is_read(
    library, monkeypatch, on_claude
):
    sentence = (
        "Inspection is scheduled with the hold point witnessed by the inspector. "
    )
    window = (
        analysis.CLAUDE_COLLECTION_PROMPT_TOKENS
        if on_claude
        else synthesis.COLLECTION_PROMPT_TOKEN_CAP
    )
    huge = sentence * (
        window // 2
    )  # one page longer than any prompt (about twice the window)
    long_ = sentence * (
        window // 40
    )  # pages that fit alone, but not a whole batch of them together
    _put("pa", [huge, long_, long_])
    _put("pb", [long_] * 6)
    _put("pc", ["Inspection is scheduled monthly.", "Inspection is scheduled yearly."])
    ids = frozenset({"pa", "pb", "pc"})
    biggest = []

    def writer(system, prompt, **_kw):
        from app import context_budget

        biggest.append(context_budget.estimate_tokens(system + prompt))
        return _cite_all(system, prompt)

    if on_claude:
        monkeypatch.setattr(
            chat_model, "provider", lambda preference=None: _FakeClaude()
        )
        monkeypatch.setattr(analysis, "collection_claude_generate", writer)
        result = analysis.collection_summary("Summarize these three documents in one page", ids, allowed_document_ids=ids,
                                             model="claude", explicit_document_selection=True)  # fmt: skip
    else:
        result = analysis.collection_summary("Summarize these three documents in one page", ids, allowed_document_ids=ids,
                                             generate=writer)  # fmt: skip
    assert result["answer_type"] == "generated", result["reason"]
    assert "did not fit" not in str(result.get("reason"))
    coverage = result["summary_coverage"]
    assert (
        coverage["processed"] == coverage["requested"] == 3
        and coverage["cited_documents"] == 3
    )
    assert (
        max(biggest) <= window
    )  # no prompt over its window: nothing was cut to make it fit


def test_w5b_batches_that_fit_are_left_as_they_were():
    items = [
        {
            "evidence_id": f"e{n}",
            "filename": "a.pdf",
            "page_start": n,
            "text": "Short passage.",
        }
        for n in range(9)
    ]
    assert synthesis._fitting_batches(
        items, batch_size=4, question="q", systems=("s",), token_cap=2500
    ) == synthesis._collection_batches(items, batch_size=4)


def _waiting(model, answer, t0, rid, out):
    t = threading.Thread(
        target=lambda: out.update(r=model._wait(answer, t0, rid), t=time.time() - t0),
        daemon=True,
    )
    t.start()
    return t


@pytest.fixture
def quick(monkeypatch):
    from app.aim_review import host_model

    monkeypatch.setattr(host_model, "POLL_SECONDS", 0.02)
    return host_model.HostModel


def _chat(root, rid, handed=True):
    host_queue._write_atomic(root / "requests" / f"{rid}.json", {"id": rid, "lane": "task", "deadline": time.time() + 60,
                                                                 "priority": host_queue.PRIORITY_INTERACTIVE})  # fmt: skip
    if handed:
        host_queue.mark_handed(root, rid)


def test_w6a_a_step_past_its_limit_behind_a_chat_keeps_waiting_while_the_app_is_between_requests(
    lane, quick
):
    model, step = quick(root=lane, timeout=0.5), "0000000000001-0001-ffffffff"
    _review_step(lane, step)
    _chat(lane, "0000000000009-0001-eeeeeeee")  # the app works on a chat question
    answer, out = lane / "answers" / f"{step}.json", {}
    t0 = time.time()
    worker = _waiting(model, answer, t0, step, out)
    time.sleep(0.7)  # past T, behind the chat
    (
        lane / "requests" / "0000000000009-0001-eeeeeeee.json"
    ).unlink()  # the chat is answered: the app is between requests
    time.sleep(0.1)
    assert (
        worker.is_alive()
    )  # the extension is kept: it does not give up now that it is next
    host_queue.mark_handed(lane, step)
    host_queue._write_atomic(answer, {"text": "{}", "host_model": ""})
    worker.join(2)
    assert out["r"] == {"text": "{}", "host_model": ""}


def test_w6b_a_step_handed_over_late_has_its_full_limit_from_then(lane, quick):
    model, step = quick(root=lane, timeout=0.5), "0000000000001-0001-ffffffff"
    _review_step(lane, step)
    _chat(lane, "0000000000009-0001-eeeeeeee")
    answer, out = lane / "answers" / f"{step}.json", {}
    t0 = time.time()
    worker = _waiting(model, answer, t0, step, out)
    time.sleep(0.75)  # handed over at 1.5 T
    host_queue.mark_handed(lane, step)
    time.sleep(0.4)  # 2.3 T in all: past 2 T, inside T from the hand-over
    assert worker.is_alive()
    host_queue._write_atomic(answer, {"text": "{}", "host_model": ""})
    worker.join(2)
    assert out["r"] == {"text": "{}", "host_model": ""}
    out.clear()
    started = time.time()
    (lane / "answers" / f"{step}.json").unlink()
    host_queue.mark_handed(lane, step)
    assert (
        model._wait(answer, started, step) is None and time.time() - started < 0.9
    )  # never more than T after hand-over
    (lane / "handed" / f"{step}.json").unlink()
    for name in list((lane / "requests").glob("0000000000009-*.json")):
        name.unlink()
    started = time.time()
    assert (
        model._wait(answer, started, step) is None and time.time() - started < 0.9
    )  # nothing ahead, never handed: T, as before


def test_w6c_a_steady_run_of_chats_cannot_hold_a_review_step_back(lane, monkeypatch):
    step = _review_step(lane)
    order = []
    for n in range(
        6
    ):  # a new chat question is always waiting when the app asks for work
        _chat(lane, f"00000000001{n:02d}-0001-eeeeeeee", handed=False)
        got = host_queue.next_request(lane)
        order.append("step" if got["id"] == step else "chat")
        if got["id"] != step:
            (lane / "requests" / f"{got['id']}.json").unlink()
        else:
            break
    assert order == ["chat"] * host_queue.MAX_CHAT_STREAK + ["step"]
    # a step that has waited YIELD_SECONDS ranks with the chats (oldest first among them)
    monkeypatch.setattr(host_queue, "YIELD_SECONDS", 0)
    assert host_queue.pending(lane)[0] == step


def test_w6d_the_mcp_server_beats_while_it_runs(lane):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "mcp_srv_w6d",
        Path(__file__).resolve().parents[2] / "scripts" / "mcp_review_server.py",
    )
    srv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(srv)
    (lane / "heartbeat").unlink()
    srv.start_heartbeat(lane)
    deadline = time.time() + 2
    while not (lane / "heartbeat").exists() and time.time() < deadline:
        time.sleep(0.02)
    assert host_queue.heartbeat_fresh(lane)


def test_w5c_a_source_too_long_even_in_pieces_is_read_in_its_first_parts_quickly_and_says_so():
    text = (
        "Line of invented text about pump P-101 rated 12 bar.\n" * 100_000
    )  # about 5 MB
    item = {
        "evidence_id": "E1",
        "document_id": "d",
        "filename": "f.pdf",
        "page_start": 7,
        "text": text,
    }
    started = time.time()
    pieces, parts = synthesis._split_source(item, 2000)
    assert (
        time.time() - started < 2
    )  # the count comes before the cutting, and the cutting stops at MAX_SOURCE_PIECES
    assert len(pieces) == synthesis.MAX_SOURCE_PIECES and parts > len(pieces)
    read = "".join(p["text"] + "\n" for p in pieces)
    assert text.startswith(
        read
    )  # consecutive pieces of the source's own text, nothing skipped between them
    partly = []
    synthesis._fitting_batches([item, {**item, "evidence_id": "E2", "text": "Short."}], batch_size=4, question="q",
                               systems=("s",), token_cap=2500, partly=partly)  # fmt: skip
    assert (
        partly
        and partly[0]["action"] == synthesis.PARTLY_READ
        and partly[0]["page_start"] == 7
    )
    assert partly[0]["parts_read"] < partly[0]["parts_total"]


def test_w5d_the_summary_says_which_parts_of_a_too_long_page_it_read(
    library, monkeypatch
):
    monkeypatch.setattr(synthesis, "MAX_SOURCE_PIECES", 3)
    sentence = (
        "Inspection is scheduled with the hold point witnessed by the inspector. "
    )
    _put(
        "pa",
        [
            sentence * (analysis.CLAUDE_COLLECTION_PROMPT_TOKENS // 2),
            "Inspection is scheduled monthly.",
        ],
    )
    _put("pb", ["Inspection is scheduled monthly.", "Inspection is scheduled yearly."])
    ids = frozenset({"pa", "pb"})
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: _FakeClaude())
    monkeypatch.setattr(
        analysis,
        "collection_claude_generate",
        lambda system, prompt, **_kw: _cite_all(system, prompt),
    )
    result = analysis.collection_summary("Summarize these two documents in one page", ids, allowed_document_ids=ids,
                                         model="claude", explicit_document_selection=True)  # fmt: skip
    assert result["answer_type"] == "generated", result["reason"]
    said = [n for n in result["notices"] if "read parts 1 to 3 of about" in n]
    assert said and said[0].startswith("pa.pdf, page 1:") and "was not read" in said[0]

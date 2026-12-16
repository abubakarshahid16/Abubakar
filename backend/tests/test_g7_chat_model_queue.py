"""Goal 7 (20 people at once): the chat turns' fair queue in front of the local model, its honest "N questions ahead" answer,
the deterministic-call memory, and the single flight of a repeated search. Invented questions and a loopback 'engine' only:
no model is run and nothing leaves the machine."""

from __future__ import annotations

import http.server
import json
import socket
import threading
import time

import pytest

from app import local_model_queue as Q
from app import model_transport
from app.config import settings


def _hold(
    user: str,
    started: threading.Event,
    release: threading.Event,
    wait_seconds: float = 30.0,
):
    with Q.asking(user, wait_seconds=wait_seconds):
        with Q.holding():
            started.set()
            release.wait(10)


def test_outside_a_chat_turn_a_call_passes_at_once():
    started, release = threading.Event(), threading.Event()
    t = threading.Thread(target=_hold, args=("p1", started, release))
    t.start()
    assert started.wait(5)
    t0 = time.monotonic()
    with Q.holding():  # no `asking`: every other caller is unchanged
        pass
    assert time.monotonic() - t0 < 0.5
    release.set()
    t.join(5)


def test_a_plain_request_that_cannot_start_in_its_budget_says_its_place_at_once():
    started, release = threading.Event(), threading.Event()
    t = threading.Thread(target=_hold, args=("p1", started, release))
    t.start()
    assert started.wait(5)
    Q._QUEUE.avg_s = 20.0  # one call takes ~20 s: a 1 s budget cannot be met
    t0 = time.monotonic()
    with pytest.raises(Q.Busy) as busy:
        with Q.asking("p2", wait_seconds=1.0):
            with Q.holding():
                pytest.fail("must not run")
    assert time.monotonic() - t0 < 2.0
    assert busy.value.ahead == 1 and busy.value.eta_s == pytest.approx(20.0)
    assert "1 question ahead of yours, about 20 s" in str(busy.value)
    assert Q.state()["refused"] == 1 and Q.state()["waiting"] == 0
    release.set()
    t.join(5)


def test_round_robin_by_person_one_busy_person_never_holds_the_others_back():
    started, release = threading.Event(), threading.Event()
    first = threading.Thread(target=_hold, args=("A", started, release))
    first.start()
    assert started.wait(5)
    order: list[str] = []
    lock = threading.Lock()

    def call(user: str, gap: float):
        time.sleep(gap)
        with Q.asking(user, wait_seconds=30.0):
            with Q.holding():
                with lock:
                    order.append(user)

    # A asks twice more before B asks once: B still goes second, not third
    threads = [
        threading.Thread(target=call, args=("A", 0.0)),
        threading.Thread(target=call, args=("A", 0.1)),
        threading.Thread(target=call, args=("B", 0.3)),
    ]
    [t.start() for t in threads]
    time.sleep(0.6)
    assert Q.state()["waiting"] == 3
    release.set()
    [t.join(10) for t in threads]
    first.join(5)
    assert order == ["A", "B", "A"]


def test_a_streamed_turn_is_told_its_place_and_its_stop_ends_the_wait():
    started, release = threading.Event(), threading.Event()
    t = threading.Thread(target=_hold, args=("A", started, release))
    t.start()
    assert started.wait(5)
    seen: list[tuple[int, float]] = []
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    t0 = time.monotonic()
    with pytest.raises(Q.Busy):
        with Q.asking(
            "B",
            wait_seconds=60.0,
            on_wait=lambda a, e: seen.append((a, e)),
            cancelled=stop.is_set,
        ):
            with Q.holding():
                pytest.fail("must not run")
    assert time.monotonic() - t0 < 3.0
    assert seen and seen[0][0] == 1
    assert Q.waiting_words(*seen[0]).startswith(
        "Waiting for the local model: 1 question ahead, about"
    )
    release.set()
    t.join(5)


@pytest.fixture
def engine(monkeypatch):
    """A loopback 'local engine' that answers every generate with an invented line and counts the calls."""
    calls = {"n": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            calls["n"] += 1
            body = json.dumps(
                {"response": "invented answer", "model": "m", "done": True}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(settings, "ollama_url", f"http://127.0.0.1:{port}")
    yield calls
    server.shutdown()


def _body(temperature: float) -> dict:
    return {
        "model": "m",
        "prompt": "an invented question",
        "stream": False,
        "options": {"temperature": temperature},
    }


def test_a_deterministic_call_of_a_chat_turn_is_asked_of_the_engine_once(engine):
    with Q.asking("A"):
        first = model_transport.post_json("/api/generate", _body(0.0), timeout=5)
        again = model_transport.post_json("/api/generate", _body(0.0), timeout=5)
    assert first == again and engine["n"] == 1
    assert Q.state()["cache_hits"] == 1


def test_a_sampled_call_or_a_call_outside_a_chat_turn_is_never_remembered(engine):
    with Q.asking("A"):
        model_transport.post_json("/api/generate", _body(0.5), timeout=5)
        model_transport.post_json("/api/generate", _body(0.5), timeout=5)
    model_transport.post_json("/api/generate", _body(0.0), timeout=5)
    model_transport.post_json("/api/generate", _body(0.0), timeout=5)
    assert engine["n"] == 4 and Q.state()["cache_hits"] == 0


def test_a_busy_model_gives_a_general_answer_its_place_in_plain_words(monkeypatch):
    from app import chat_answers, chat_model

    def busy(*a, **k):
        raise Q.Busy(3, 27.0)

    monkeypatch.setattr(chat_model, "generate", busy)
    out = chat_answers.general(
        "an invented question", styles=[], history="", preference="local"
    )
    assert out["answer_type"] == "model_unavailable" and out["model_busy"] is True
    assert out["reason"].startswith(
        "The local model is answering other people's questions: 3 questions ahead of yours, about 27 s"
    )


def test_the_same_search_asked_while_it_runs_is_run_once(monkeypatch):
    from app import search

    runs = {"n": 0}

    def slow(question, *a, **k):
        runs["n"] += 1
        time.sleep(0.5)
        return {"query": question, "hits": [], "mode": "keyword"}

    monkeypatch.setattr(search, "_search", slow)
    monkeypatch.setattr(search, "_library_stamp", lambda: ("invented",))
    out: list[dict] = []
    threads = [
        threading.Thread(
            target=lambda: out.append(
                search.search(
                    "an invented question", allowed_document_ids=frozenset({"d1"})
                )
            )
        )
        for _ in range(6)
    ]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert runs["n"] == 1 and len(out) == 6
    assert sum(1 for r in out if r.get("cached")) == 5
    # another readable scope is another search (access, rule 5): never served from this one
    search.search("an invented question", allowed_document_ids=frozenset({"d2"}))
    assert runs["n"] == 2

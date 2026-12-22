"""SEVERAL CLAUDE SESSIONS SIDE BY SIDE (owner, 22 Dec 2026: "why 7 hours when we are using Claude"): the file queue hands each waiting step
to one session only, and a session that ended gives its step back. Invented values; no model, no network."""

from __future__ import annotations

import os
import threading
import time

import pytest

from app.aim_review import host_queue as Q


@pytest.fixture
def root(tmp_path):
    Q._write_atomic(tmp_path / "host_status.json", {"capacity": 3})
    return tmp_path


def _ask(root, n, **more):
    rid = f"{int(time.time() * 1000):013d}-{n:04d}-invented"
    Q._write_atomic(root / "requests" / f"{rid}.json", {"id": rid, "lane": "task", "deadline": time.time() + 600, "step": "x", **more})
    return rid


def test_two_sessions_never_get_the_same_step(root):
    a, b = _ask(root, 1), _ask(root, 2)
    for w in ("w1", "w2", "w3"):
        Q.touch_heartbeat(root, w)
    assert Q.next_request(root, None, "w1")["id"] == a
    assert Q.next_request(root, None, "w2")["id"] == b
    assert Q.next_request(root, None, "w3") is None  # both are being answered
    assert Q.next_request(root, None, "w1")["id"] == a  # asked again without an answer: its own step, nobody else's
    assert {r["id"] for r in Q.in_hand(root)} == {a, b}


def test_many_sessions_asking_at_the_same_moment_each_get_another_step(root):
    pytest.importorskip("fcntl")  # the file lock of macOS and Linux; elsewhere one session is kept
    ids = {_ask(root, n) for n in range(8)}
    got, workers = [], [f"w{n}" for n in range(8)]
    for w in workers:
        Q.touch_heartbeat(root, w)
    start = threading.Barrier(8)

    def ask(w):
        start.wait()
        got.append(Q.next_request(root, None, w)["id"])

    threads = [threading.Thread(target=ask, args=(w,)) for w in workers]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert sorted(got) == sorted(ids)


def test_a_session_that_ended_gives_its_step_to_the_next_one(root):
    a = _ask(root, 1)
    Q.touch_heartbeat(root, "w1")
    Q.touch_heartbeat(root, "w2")
    assert Q.next_request(root, None, "w1")["id"] == a
    Q.end_worker(root, "w1")
    assert Q.in_hand(root) == []
    assert Q.next_request(root, None, "w2")["id"] == a
    assert Q.next_request(root, None, "w1") is None  # and it stays the second one's


def test_a_session_silent_for_long_is_taken_as_ended(root):
    a = _ask(root, 1)
    Q.touch_heartbeat(root, "w1")
    Q.next_request(root, None, "w1")
    later = time.time() + Q.WORKER_SILENT_SECONDS + 5
    assert Q.held_by_another(root, a, "w2") and not Q.held_by_another(root, a, "w2", later)


def test_busy_only_when_every_session_has_a_step(root):
    for n, w in enumerate(("w1", "w2", "w3"), 1):
        assert not Q.all_busy(root)
        _ask(root, n)
        Q.touch_heartbeat(root, w)
        Q.next_request(root, None, w)
    assert Q.all_busy(root)


def test_one_session_when_the_helper_says_nothing_as_before(tmp_path):
    assert Q.capacity(tmp_path) == 1
    a = _ask(tmp_path, 1)
    Q.touch_heartbeat(tmp_path)
    assert Q.next_request(tmp_path)["id"] == a and Q.next_request(tmp_path)["id"] == a
    assert Q.all_busy(tmp_path) and Q.working(tmp_path)["id"] == a


def test_waiting_steps_count_as_busy_but_never_the_askers_own(root):
    ids = [_ask(root, n) for n in range(Q.capacity(root))]
    assert Q.all_busy(root) and not Q.all_busy(root, besides=ids[0])


def test_the_beat_file_of_a_session_long_gone_is_swept(root):
    for w in ("old", "new"):
        Q.touch_heartbeat(root, w)
    old = root / "workers" / "old.beat"
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    Q.sweep_workers(root)
    assert not old.exists() and (root / "workers" / "new.beat").exists()

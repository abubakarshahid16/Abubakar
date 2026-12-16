"""Library health (owner, 16 Dec 2026): a READY document whose vectors dense search cannot use is re-queued for the worker's own
embed step, at server start and by an administrator; bounded, idempotent, one document at a time; a document already searchable,
one gone, not ready, asked to stop or held by a live claim is untouched. Invented data only; a fake embedder (no model is loaded)."""

from __future__ import annotations

import numpy as np
import pytest

from app import db, embedder, fts_index, job_queue, library_health, vector_store
from app.config import settings
from app.db import connect
from app.embedder import EMBEDDING_DIM, EmbedderConfig, embedding_tag
from app.ingest import IngestionWorker

#: A vector written by an older build: the model's name with no input-format suffix (not searchable).
BARE_TAG = EmbedderConfig().model_file


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "vector_backend", "numpy")
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    vector_store.reset()
    library_health.reset()
    yield
    library_health.reset()
    vector_store.reset()
    db.reset_connection()


class FakeEmbedder:
    """Deterministic unit vectors from the passage text; no model is loaded."""

    config = EmbedderConfig()

    @staticmethod
    def passage_input(heading, body):
        return body

    @staticmethod
    def vector_of(text: str) -> np.ndarray:
        rng = np.random.default_rng(abs(hash(text)) % (2**32))
        v = rng.standard_normal(EMBEDDING_DIM).astype(np.float32)
        return v / np.linalg.norm(v)

    def embed_passages(self, texts):
        return [self.vector_of(t) for t in texts]


@pytest.fixture
def fake_model(monkeypatch):
    calls = []

    def instance(_config=None):
        calls.append(1)
        return FakeEmbedder()

    monkeypatch.setattr(embedder.Embedder, "instance", staticmethod(instance))
    return calls


def _unit(seed: int, n: int) -> np.ndarray:
    x = np.random.default_rng(seed).standard_normal((n, EMBEDDING_DIM)).astype(np.float32)
    return x / np.linalg.norm(x, axis=1, keepdims=True)


def _add(doc: str, n: int, tag: str | None, status: str = "ready", seed: int = 1) -> None:
    conn = connect()
    with conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, chunk_count)"
            " VALUES (?, ?, ?, 1, 'p', ?, '2026-12-16T00:00:00Z', ?)",
            (doc, f"{doc}.pdf", doc, status, n),
        )
        for i, v in enumerate(_unit(seed, n)):
            cid = f"{doc}:c{i}"
            conn.execute(
                "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, kind, section, text,"
                " token_count, content_hash, retrievable) VALUES (?, ?, 'a.pdf', ?, 1, 1, 'prose', 'Invented heading', ?, 4, ?, 1)",
                (cid, doc, i, f"invented passage {cid}", cid),
            )
            if tag is not None:
                conn.execute(
                    "INSERT INTO chunk_vectors (chunk_id, document_id, dim, vector, model, created_at)"
                    " VALUES (?, ?, ?, ?, ?, '2026-12-16T00:00:00Z')",
                    (cid, doc, EMBEDDING_DIM, v.tobytes(), tag),
                )


def _vectors(doc: str) -> list[tuple]:
    return [tuple(r) for r in connect().execute(
        "SELECT chunk_id, model, vector, created_at FROM chunk_vectors WHERE document_id = ? ORDER BY chunk_id", (doc,))]


def _jobs(doc: str) -> list[str]:
    return [r[0] for r in connect().execute(
        "SELECT state FROM jobs WHERE document_id = ? AND stage = ?", (doc, library_health.STAGE))]


def _search(doc: str, chunk_index: int) -> set[str]:
    q = FakeEmbedder.vector_of(f"invented passage {doc}:c{chunk_index}")
    hits = vector_store.search(lambda: q, limit=5, allowed_document_ids=frozenset({doc, "good"}))
    return {h["chunk_id"] for h in hits}


def test_a_stale_tag_is_queued_then_searchable_after_the_embed_step(fake_model):
    _add("stale1", 3, BARE_TAG, seed=2)
    _add("good", 2, embedding_tag(), seed=3)
    good_before = _vectors("good")
    assert library_health.stale_documents() == ["stale1"]
    assert "stale1:c0" not in _search("stale1", 0), "vacuous: the stale vector was already searchable"

    first = library_health.queue_stale()
    assert first == {"stale_documents": 1, "queued": 1, "already_queued": 0}
    again = library_health.queue_stale()  # idempotent: one open job per document
    assert again == {"stale_documents": 1, "queued": 0, "already_queued": 1}
    assert _jobs("stale1") == ["queued"] and _jobs("good") == []

    result = library_health.run_one(IngestionWorker())
    assert result["state"] == job_queue.DONE and result["embedded"] == 3
    assert {r[1] for r in _vectors("stale1")} == {embedding_tag()}
    assert "stale1:c0" in _search("stale1", 0), "after the embed step the chunk is found by meaning"
    assert library_health.stale_documents() == []
    assert _vectors("good") == good_before, "an already searchable document was touched"
    row = connect().execute("SELECT status, embedded_count FROM documents WHERE id = 'stale1'").fetchone()
    assert tuple(row) == ("ready", 3)
    assert library_health.run_one(IngestionWorker()) is None  # nothing waits
    assert _jobs("stale1") == ["done"]


def test_a_document_with_no_vector_at_all_is_queued_too(fake_model):
    _add("bare", 2, None)
    assert library_health.stale_documents() == ["bare"]
    library_health.queue_stale()
    assert library_health.run_one(IngestionWorker())["embedded"] == 2
    assert library_health.stale_documents() == []


def test_already_good_documents_are_untouched_and_nothing_is_queued(fake_model):
    _add("good", 2, embedding_tag())
    _add("legacy_ok", 2, f"{BARE_TAG}+heading-v1")  # a legacy input format dense search still uses
    assert library_health.queue_stale()["queued"] == 0
    assert library_health.run_one(IngestionWorker()) is None
    assert fake_model == [], "the model was loaded although nothing was stale"


def test_a_document_deleted_after_it_was_queued_is_never_written(fake_model):
    _add("gone", 2, BARE_TAG)
    library_health.queue_stale()
    conn = connect()
    with conn:
        conn.execute("DELETE FROM documents WHERE id = 'gone'")  # its chunks, vectors and job go with it (cascade)
    assert library_health.run_one(IngestionWorker()) is None
    assert connect().execute("SELECT COUNT(*) FROM chunk_vectors WHERE document_id = 'gone'").fetchone()[0] == 0
    assert fake_model == []


@pytest.mark.parametrize("change", ["not_ready", "stop_asked", "claimed"])
def test_a_document_in_use_is_left_untouched(fake_model, change):
    _add("busy", 2, BARE_TAG)
    library_health.queue_stale()
    before = _vectors("busy")
    conn = connect()
    with conn:
        if change == "not_ready":  # re-ingesting a new revision
            conn.execute("UPDATE documents SET status = 'chunking' WHERE id = 'busy'")
        elif change == "stop_asked":
            conn.execute("UPDATE documents SET stop_requested_at = '2026-12-16T00:00:00Z' WHERE id = 'busy'")
        else:
            conn.execute("UPDATE documents SET claimed_by = 'another-worker', claimed_at = ? WHERE id = 'busy'",
                         (job_queue.now_iso(),))
    result = library_health.run_one(IngestionWorker())
    assert result["state"] == "skipped" and result["embedded"] == 0
    assert _vectors("busy") == before and fake_model == []
    assert library_health.queue_stale()["stale_documents"] == 0  # and it is not queued again while in use


def test_a_failed_embed_is_recorded_retried_then_poisoned(monkeypatch):
    def broken(_config=None):
        raise RuntimeError("invented failure")

    monkeypatch.setattr(embedder.Embedder, "instance", staticmethod(broken))
    monkeypatch.setattr(settings, "job_retry_base_seconds", 0)
    _add("flaky", 1, BARE_TAG)
    library_health.queue_stale()
    states = [library_health.run_one(IngestionWorker())["state"] for _ in range(settings.job_max_retries + 1)]
    assert states[-1] == job_queue.POISONED and set(states[:-1]) == {job_queue.RETRYING}
    assert library_health.run_one(IngestionWorker()) is None  # a poisoned job is not taken again by itself
    assert {r[1] for r in _vectors("flaky")} == {BARE_TAG}


def test_the_worker_takes_one_job_in_idle_time(fake_model):
    _add("s1", 1, BARE_TAG, seed=4)
    _add("s2", 1, BARE_TAG, seed=5)
    library_health.queue_stale()
    worker = IngestionWorker()
    assert worker._drain_re_embed() is True
    assert sorted(s for d in ("s1", "s2") for s in _jobs(d)) == ["done", "queued"]  # one document per step
    assert worker._drain_re_embed() is True and worker._drain_re_embed() is False


def test_the_check_runs_at_server_start(fake_model):
    _add("s1", 1, BARE_TAG)
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app):
        pass
    assert _jobs("s1") in (["queued"], ["running"], ["done"])


def test_the_administration_route_counts_and_queues(fake_model):
    from fastapi.testclient import TestClient

    from app.main import app

    _add("stale1", 2, BARE_TAG)
    _add("good", 1, embedding_tag())
    library_health.reset()
    client = TestClient(app)
    body = _wait_counted(client)
    assert body["of_documents"] == 2 and body["stale_vector_documents"] == 1 and body["stale_vectors"] == 2
    assert body["kind_not_routed"] == 2 and body["kind_needs_engineer"] == 0
    queued = client.post("/api/admin/library-health/re-embed").json()
    assert queued["stale_documents"] == 1 and queued["queued"] + queued["already_queued"] == 1


def _wait_counted(client, tries: int = 100) -> dict:
    import time

    for _ in range(tries):
        body = client.get("/api/admin/library-health").json()
        if not body["counting"]:
            return body
        time.sleep(0.05)
    raise AssertionError("the count never finished")


def test_the_route_answers_at_once_while_a_slow_count_runs_in_the_background(fake_model, monkeypatch):
    """W1 (walk 17 Dec): the route never waits for the count. A count that takes seconds must not delay the answer."""
    import threading
    import time

    from fastapi.testclient import TestClient

    from app.main import app

    library_health.reset()
    gate = threading.Event()
    real = library_health.counts

    def slow(conn=None):
        gate.wait(5)
        return real(conn)

    monkeypatch.setattr(library_health, "counts", slow)
    _add("good", 1, embedding_tag())
    client = TestClient(app)
    t0 = time.perf_counter()
    first = client.get("/api/admin/library-health").json()
    assert time.perf_counter() - t0 < 1.0
    assert first["counting"] is True and first["of_documents"] is None and first["stale_vectors"] is None
    gate.set()
    done = _wait_counted(client)
    assert done["of_documents"] == 1 and done["stale_vectors"] == 0
    t0 = time.perf_counter()
    again = client.get("/api/admin/library-health").json()
    assert time.perf_counter() - t0 < 1.0 and again["of_documents"] == 1


def test_a_realistic_library_is_answered_in_under_a_second(fake_model):
    """600 invented documents, 30,000 invented small vectors: the first answer is immediate and the counts follow."""
    import time

    from fastapi.testclient import TestClient

    from app.main import app

    library_health.reset()
    conn = connect()
    stamp = "2026-12-16T00:00:00Z"
    blob = b"\0" * 64
    with conn:
        for d in range(600):
            conn.execute(
                "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at, chunk_count)"
                " VALUES (?, ?, ?, 1, 'p', 'ready', ?, 50)", (f"d{d}", f"d{d}.pdf", f"d{d}", stamp))
            conn.executemany(
                "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, kind, section, text,"
                " token_count, content_hash, retrievable) VALUES (?, ?, 'a.pdf', ?, 1, 1, 'prose', 'h', 'invented', 4, ?, 1)",
                [(f"d{d}:{i}", f"d{d}", i, f"d{d}:{i}") for i in range(50)])
            conn.executemany(
                "INSERT INTO chunk_vectors (chunk_id, document_id, dim, vector, model, created_at) VALUES (?, ?, 1, ?, ?, ?)",
                [(f"d{d}:{i}", f"d{d}", blob, BARE_TAG, stamp) for i in range(50)])
    client = TestClient(app)
    t0 = time.perf_counter()
    first = client.get("/api/admin/library-health").json()
    assert time.perf_counter() - t0 < 1.0
    done = _wait_counted(client, tries=400)
    assert done["of_documents"] == 600 and done["stale_vectors"] == 30000 and done["stale_vector_documents"] == 600
    assert first["counting"] is True or first["of_documents"] == 600


def test_a_failing_count_starts_one_thread_per_minute_and_says_why(monkeypatch):
    """Review A: 30 polls of a count that keeps failing start ONE count; the page then gets a plain message, not "counting" for ever."""
    import time

    library_health.reset()
    starts = []

    def boom():
        starts.append(1)
        raise RuntimeError("invented failure with private words")

    t = 1000.0
    for _ in range(30):
        library_health.cached(boom, now=t)
        t += 0.1
    deadline = time.time() + 3
    while time.time() < deadline and library_health._cache["running"]:
        time.sleep(0.02)
    for _ in range(30):
        library_health.cached(boom, now=t)
        t += 0.1
    assert len(starts) == 1
    assert library_health._cache["failed"]["reason"] == "RuntimeError"
    library_health.cached(boom, now=t + 61)  # the floor has passed: one more
    deadline = time.time() + 3
    while time.time() < deadline and len(starts) < 2:
        time.sleep(0.02)
    assert len(starts) == 2


def test_the_route_shows_the_failure_message_and_stops_counting(monkeypatch):
    import time

    from fastapi.testclient import TestClient

    from app.main import app

    library_health.reset()
    monkeypatch.setattr(library_health, "counts", lambda conn=None: (_ for _ in ()).throw(ValueError("x")))
    client = TestClient(app)
    first = client.get("/api/admin/library-health").json()
    assert first["counting"] is True
    deadline = time.time() + 3
    body = first
    while time.time() < deadline and body["counting"]:
        time.sleep(0.05)
        body = client.get("/api/admin/library-health").json()
    assert body["counting"] is False and "could not be counted (ValueError)" in body["count_error"]
    assert "tried again at" in body["count_error"] and "x" not in body["count_error"].split("(ValueError)")[1][:3]


def test_a_count_started_before_an_action_is_not_stored(fake_model):
    """Review A: forget() bumps the generation; a count that started before it stores nothing."""
    import threading
    import time

    library_health.reset()
    release = threading.Event()

    def slow():
        release.wait(3)
        return {"of_documents": 99}

    library_health.cached(slow, now=1.0)
    library_health.forget()  # an action of the page while the count runs
    release.set()
    deadline = time.time() + 3
    while time.time() < deadline and library_health._cache["running"]:
        time.sleep(0.02)
    assert library_health._cache["value"] is None
    value, _, _ = library_health.cached(lambda: {"of_documents": 1}, now=2.0)  # the dropped count left the floor open
    deadline = time.time() + 3
    while time.time() < deadline and library_health._cache["value"] is None:
        time.sleep(0.02)
    assert library_health._cache["value"] == {"of_documents": 1}

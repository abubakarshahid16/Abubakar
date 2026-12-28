"""The Dashboard's counts are kept beside the index, not read from every passage each time (24 Dec 2026): the same numbers as before."""

from __future__ import annotations

import random
import threading

import numpy as np
import pytest

from app import embedder, fts_index, metrics, vector_store
from app.config import settings


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from app import db

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "vector_backend", "sqlite_vec")
    db.reset_connection()
    vector_store.reset()
    db.init_db()
    made = db.connect()
    fts_index.ensure_schema(made)
    yield made
    vector_store.reset()
    db.reset_connection()


def _write(conn, doc: str, passages: int, stale: int = 0) -> None:
    """The document's passages, vectors and keyword rows, all written anew."""
    vector = np.ones(embedder.EMBEDDING_DIM, dtype="f4").tobytes()
    with conn:
        conn.execute("DELETE FROM chunk_vectors WHERE document_id = ?", (doc,))
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (doc,))
        conn.execute(
            "INSERT OR IGNORE INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
            " VALUES (?, ?, ?, 1, 'x', 'ready', '2026')",
            (doc, f"{doc}.pdf", doc),
        )
        for i in range(passages):
            chunk = f"{doc}-{i}"  # the app's passage ids stay the same when a paper is read again
            conn.execute(
                "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash,"
                " retrievable) VALUES (?, ?, 'f', ?, 1, 1, 'valve pressure', 2, 'h', 1)",
                (chunk, doc, i),
            )
            conn.execute(
                "INSERT INTO chunk_vectors (chunk_id, document_id, model, vector, dim, created_at) VALUES (?, ?, ?, ?, 384, '2026')",
                (chunk, doc, "old" if i < stale else embedder.embedding_tag(), vector),
            )
        fts_index._index_rows(conn, doc)


def _drop(conn, doc: str) -> None:
    with conn:
        conn.execute("DELETE FROM chunk_vectors WHERE document_id = ?", (doc,))
        fts_index.delete_document_rows(conn, doc)
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (doc,))
        conn.execute("DELETE FROM documents WHERE id = ?", (doc,))


def _plain(conn) -> dict[str, int]:
    return dict(
        tuple(r)
        for r in conn.execute(
            "SELECT document_id, COUNT(*) FROM chunks_fts GROUP BY document_id"
        )
    )


def _check(conn, step) -> None:
    plain = _plain(conn)
    kept = {d: n for d, n in fts_index.counts_by_document(conn).items() if n}
    assert kept == plain, step
    some = frozenset(sorted(plain)[::2])
    assert fts_index.indexed_count(allowed_document_ids=some) == sum(
        plain[d] for d in some
    )
    for doc in plain:
        assert fts_index.indexed_count(doc, allowed_document_ids=some) == (
            plain[doc] if doc in some else 0
        )
    assert vector_store._counts() == vector_store._count_vectors(conn, None), step


@pytest.mark.parametrize("seed", range(6))
def test_the_kept_counts_are_the_counted_ones_after_any_change(conn, seed):
    rng = random.Random(seed)
    for step in range(25):
        doc = f"d{rng.randrange(6)}"
        if rng.random() < 0.3:
            _drop(conn, doc)
        else:
            size = rng.randrange(5)
            _write(conn, doc, size, stale=rng.randrange(size + 1))
        if rng.random() < 0.5:
            vector_store.sync()
        if rng.random() < 0.8:
            _check(conn, step)
    vector_store.sync()
    _check(conn, "end")
    assert metrics.corpus()["chunks_indexed_keyword"] == sum(_plain(conn).values())


def test_only_what_changed_is_read(conn, monkeypatch):
    for i in range(4):
        _write(conn, f"d{i}", 2)
    vector_store.sync()
    fts_index.counts_by_document(conn)
    _write(conn, "d4", 3, stale=1)
    asked, read = [], []
    real = vector_store._count_vectors

    def count(main, document_ids):
        asked.append(document_ids)
        return real(main, document_ids)

    monkeypatch.setattr(vector_store, "_count_vectors", count)
    assert vector_store._counts() == (10, 1) and asked == [["d4"]]
    conn.set_trace_callback(read.append)
    assert fts_index.counts_by_document(conn)["d4"] == 3
    conn.set_trace_callback(None)
    assert not [q for q in read if "GROUP BY" in q]


def test_an_index_from_before_is_counted_at_the_start_and_a_read_never_writes(conn):
    _write(conn, "a", 2)
    _write(conn, "b", 3)
    with conn:
        conn.execute("DELETE FROM keyword_index_documents")
    kept = "SELECT COUNT(*) FROM keyword_index_documents"
    assert fts_index.counts_by_document(conn) == {"a": 2, "b": 3}
    assert conn.execute(kept).fetchone()[0] == 0 and not conn.in_transaction
    assert fts_index.recount_documents() == 2
    assert conn.execute(kept).fetchone()[0] == 2 and not conn.in_transaction


def test_an_older_versions_changes_are_seen_after_the_next_start(conn):
    """The older app does not keep the numbers; a paper swapped for another of the same size leaves the total as it was."""
    _write(conn, "a", 5)
    with conn:
        conn.execute("UPDATE chunks_fts SET document_id = 'b' WHERE document_id = 'a'")
    fts_index.recount_documents()
    assert fts_index.counts_by_document(conn) == {"b": 5}


def test_the_start_counts_before_the_worker_runs():
    import inspect

    from app import main

    start = inspect.getsource(main.lifespan)
    assert 0 < start.index("recount_documents(") < start.index("start_worker(")


def test_a_write_that_is_rolled_back_leaves_the_old_numbers(conn):
    _write(conn, "a", 2)
    with pytest.raises(ZeroDivisionError), conn:
        conn.execute("DELETE FROM chunks WHERE id = 'a-0'")
        fts_index._index_rows(conn, "a")
        assert fts_index.counts_by_document(conn) == {"a": 1}
        1 / 0  # noqa: B018
    assert fts_index.counts_by_document(conn) == {"a": 2} == _plain(conn)


def test_counting_beside_a_busy_writer_never_keeps_a_wrong_number(conn):
    """Request threads count while another connection writes and removes papers, also right after an old index was opened."""
    from app import db

    for i in range(4):
        _write(conn, f"d{i}", 2)
    stop, faults = threading.Event(), []

    def reader():
        mine = db.connect()
        while not stop.is_set():
            try:
                fts_index.counts_by_document(mine)
            except Exception as exc:  # noqa: BLE001 - reported below
                faults.append(exc)
        db.close_thread_connection()

    threads = [threading.Thread(target=reader) for _ in range(3)]
    for t in threads:
        t.start()
    rng = random.Random(1)
    for step in range(120):
        doc = f"d{rng.randrange(6)}"
        if step % 20 == 0:
            with conn:
                conn.execute("DELETE FROM keyword_index_documents")
        _drop(conn, doc) if rng.random() < 0.3 else _write(conn, doc, rng.randrange(6))
    stop.set()
    for t in threads:
        t.join()
    assert faults == []
    assert fts_index.counts_by_document(conn) == _plain(conn)


def test_an_index_of_another_model_is_not_believed(conn, monkeypatch):
    _write(conn, "a", 2)
    vector_store.sync()
    monkeypatch.setattr(embedder, "PASSAGE_INPUT_VERSION", "another")
    assert vector_store._counted_in_index() == {}
    assert vector_store._counts() == (0, 2)


def test_the_data_folder_is_walked_once_in_a_while(conn, tmp_path, monkeypatch):
    first = metrics._directory_size()
    (tmp_path / "more.txt").write_text("x" * 100, encoding="utf-8")
    assert metrics._directory_size() == first
    monkeypatch.setattr(metrics, "DIRECTORY_SIZE_TTL_SECONDS", -1)
    assert metrics._directory_size() > first


@pytest.mark.parametrize(("waited", "stalled"), [(20, False), (4000, True)])
def test_work_that_came_in_after_a_quiet_time_is_not_a_standstill(
    conn, waited, stalled
):
    """621 papers arrived after a quiet hour and the app said "stalled" in the first seconds (24 Dec 2026)."""
    import time
    from datetime import UTC, datetime, timedelta

    from app.ingest import IngestionWorker

    at = (datetime.now(UTC) - timedelta(seconds=waited)).isoformat()
    with conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at)"
            " VALUES ('p', 'P.pdf', 'p', 1, 'x', 'queued', ?)",
            (at,),
        )
    worker = IngestionWorker()
    worker.last_progress = time.time() - 4000
    reasons = worker.status()["stalled_reasons"]
    assert any("no_progress" in r for r in reasons) is stalled


def _text(conn, doc: str, ordinal: int, text: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash,"
            " retrievable) VALUES (?, ?, 'f', ?, ?, 1, ?, 2, 'h', 1)",
            (f"{doc}-t{ordinal}", doc, ordinal, ordinal, text),
        )


def test_expected_deliverables_are_read_from_a_paper_once(conn, monkeypatch):
    from app import deliverables

    _write(conn, "a", 0)
    _write(conn, "b", 0)
    _text(conn, "a", 7, "WBS 1.2 shall submit a drawing.")
    _text(conn, "b", 8, "Section 3.4: submit a report. ")
    read, real = [], deliverables.read_asked

    def read_asked(document_ids):
        read.extend(document_ids)
        return real(document_ids)

    monkeypatch.setattr(deliverables, "read_asked", read_asked)

    def rows(scope):
        deliverables.infer_expectations(allowed_document_ids=frozenset(scope))
        return sorted(
            (
                r["wbs_code"],
                r["deliverable_type"],
                r["source_document_id"],
                r["source_page"],
            )
            for r in deliverables.expected_missing(
                allowed_document_ids=frozenset(scope)
            )
        )

    both = [("1.2", "drawing", "a", 7), ("3.4", "report", "b", 8)]
    assert rows({"a", "b"}) == both and read == ["a", "b"]
    writes = conn.total_changes
    assert rows({"a", "b"}) == both and read == ["a", "b"]
    assert conn.total_changes == writes, "nothing changed, nothing is written"
    assert rows({"a"}) == both[:1] and rows(set()) == []
    _text(conn, "b", 9, "WBS 5.6 deliverable: a drawing")
    assert rows({"a", "b"}) == [*both, ("5.6", "drawing", "b", 9)] and read[2:] == ["b"]


def test_what_papers_ask_for_is_read_ahead_after_a_start_and_nothing_is_written(
    conn, monkeypatch
):
    from app import deliverables, warmup
    from app.config import settings

    monkeypatch.setattr(settings, "startup_warmup", True)
    _write(conn, "a", 0)
    _write(conn, "b", 0)
    _text(conn, "a", 7, "WBS 1.2 shall submit a drawing.")
    _text(conn, "b", 8, "Section 3.4: submit a report. ")
    monkeypatch.setattr(deliverables, "READ_AT_ONCE", 1)
    before = list(conn.iterdump())
    names = [name for name, _step in warmup.STEPS]
    assert names.index("deliverables") < names.index("acronyms")
    warmup.start((("deliverables", dict(warmup.STEPS)["deliverables"]),)).join(30)
    assert warmup.status()["deliverables"]["ok"] is True, warmup.status()
    assert list(conn.iterdump()) == before

    def not_again(_ids):
        raise AssertionError("read again at the first opening")

    monkeypatch.setattr(deliverables, "read_asked", not_again)
    found = deliverables.infer_expectations(allowed_document_ids=frozenset({"b"}))
    assert [(i["wbs_code"], i["source_document_id"]) for i in found] == [("3.4", "b")]


def test_the_dashboards_two_slow_answers_are_worked_out_first_after_a_start_and_nothing_is_written(
    conn, monkeypatch
):
    from fastapi.testclient import TestClient

    from app import dashboard_brief, main, warmup
    from app.config import settings

    monkeypatch.setattr(settings, "startup_warmup", True)
    _write(conn, "a", 0)
    monkeypatch.setattr(settings, "watch_folder", "")
    first = warmup.STEPS[0]
    monkeypatch.setattr(warmup, "STEPS", ())
    with TestClient(main.app):  # a start makes its tables before the warm-up
        pass
    seen, brief, figures = [], dashboard_brief.brief, main.review_dashboard_figures
    monkeypatch.setattr(
        dashboard_brief,
        "brief",
        lambda s, **how: seen.append(s.allowed_document_ids) or brief(s, **how),
    )
    monkeypatch.setattr(
        main,
        "review_dashboard_figures",
        lambda s: seen.append(s.allowed_document_ids) or figures(s),
    )
    before = list(conn.iterdump())
    name, step = first
    assert name == "dashboard"  # the page the app opens on
    warmup.start(((name, step),)).join(30)
    assert warmup.status()[name]["ok"] is True, warmup.status()
    assert seen == [frozenset({"a"})] * 2 and list(conn.iterdump()) == before


def test_a_paper_taken_out_of_the_index_takes_its_number_with_it(conn):
    """`sheet_chunks.withhold` (a workbook marked as the comment-sheet template) goes through the one function that keeps the numbers."""
    import inspect

    from app import sheet_chunks

    assert "fts_index.delete_document_rows(conn" in inspect.getsource(
        sheet_chunks.withhold
    )
    _write(conn, "a", 2)
    _write(conn, "b", 3)
    with conn:
        fts_index.delete_document_rows(conn, "b")
    kept = conn.execute(
        "SELECT document_id, passages FROM keyword_index_documents"
    ).fetchall()
    assert [tuple(r) for r in kept] == [("a", 2)]


def test_what_search_leaves_out_is_added_up_without_reading_its_text(conn):
    for doc in ("a", "b"):
        _write(conn, doc, 1)
    with conn:
        conn.executemany(
            "INSERT INTO exclusions (document_id, scope, rule, text_sample, text_length, clause_headings, created_at)"
            " VALUES (?, 'chunk', ?, 'invented', ?, ?, '2026')",
            [
                ("a", "short", 5, 0),
                ("a", "short", 7, 2),
                ("b", "short", 1, 0),
                ("b", "header", 9, 1),
            ],
        )
    asked: list[str] = []
    conn.set_trace_callback(asked.append)
    rows = metrics.exclusions()
    conn.set_trace_callback(None)
    assert [tuple(r.values()) for r in rows] == [
        ("chunk", "short", 3, 13, 2),
        ("chunk", "header", 1, 9, 1),
    ]
    assert [tuple(r.values()) for r in metrics.exclusions(["b"])] == [
        ("chunk", "header", 1, 9, 1),
        ("chunk", "short", 1, 1, 0),
    ]
    (query,) = [q for q in asked if "FROM exclusions" in q]
    plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + query))
    assert "USING COVERING INDEX idx_exclusions_totals" in plan


def test_a_reviews_counts_come_from_the_index_and_other_reads_keep_their_order(conn):
    from app import main, review, submittal_review

    review.ensure_schema()
    submittal_review.ensure_schema()
    asked = []
    conn.set_trace_callback(asked.append)
    main._finding_counts("run-1")
    conn.set_trace_callback(None)
    counted = [q for q in asked if "AS draft" in q]
    assert len(counted) == 1

    def plan(sql):
        return " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql))

    assert "COVERING INDEX idx_review_findings_run_counts" in plan(counted[0])
    others = [
        f"SELECT {what} FROM review_findings WHERE review_run_id = 'run-1'{more}"
        for what in ("*", "id", "COUNT(*)", "compliance_status, origin")
        for more in ("", " AND origin = 'chat'", " AND compliance_status = 'COMPLIANT'", " AND origin IS NOT 'chat'", " ORDER BY updated_at DESC")
    ]
    before = [plan(q) for q in others]
    with conn:
        conn.execute("DROP INDEX idx_review_findings_run_counts")
    assert [plan(q) for q in others] == before


def test_a_paper_whose_passages_were_written_anew_is_read_again(conn, monkeypatch):
    """The mark of a paper is its last passage's row: not one passage is counted at an opening, and a new reading is still seen."""
    from app import deliverables

    _write(conn, "a", 0)
    _text(conn, "a", 7, "WBS 1.2 shall submit a drawing.")
    scope = frozenset({"a"})
    assert [i["wbs_code"] for i in deliverables.infer_expectations(allowed_document_ids=scope)] == ["1.2"]
    with conn:
        conn.execute("DELETE FROM chunks WHERE document_id = 'a'")
    _write(conn, "a", 1)
    _text(conn, "a", 7, "WBS 3.4 shall submit a drawing.")
    assert [i["wbs_code"] for i in deliverables.infer_expectations(allowed_document_ids=scope)] == ["3.4"]


def test_the_dashboards_totals_come_from_each_papers_own_numbers(conn):
    """Counting 1.3 million passages and 0.6 million vectors took 1 to 4 seconds after every quiet spell (live, 25 Dec 2026)."""
    _write(conn, "a", 3)
    _write(conn, "b", 2)
    with conn:
        conn.execute("UPDATE documents SET chunk_count = 3, chunk_count_total = 5, embedded_count = 3 WHERE id = 'a'")
        conn.execute("UPDATE documents SET chunk_count = 2, chunk_count_total = 2, embedded_count = 2 WHERE id = 'b'")
    asked: list[str] = []
    conn.set_trace_callback(asked.append)
    try:
        whole, one = metrics.corpus(), metrics.corpus({"a"})
    finally:
        conn.set_trace_callback(None)
    assert (whole["chunks_total"], whole["chunks_embedded"]) == (7, 5)
    assert (one["chunks_total"], one["chunks_embedded"]) == (5, 3)
    walked = [q for q in asked if "COUNT(*) FROM chunk" in q and "retrievable = 2" not in q]
    assert walked == []

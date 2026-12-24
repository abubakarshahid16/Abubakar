"""The flat table of the search by meaning gives the index's own exact answer, whatever changed since it was written (25 Dec 2026)."""

from __future__ import annotations

import os

import numpy as np
import pytest

from app import db, live_guard, vector_store, vector_table, warmup
from app.config import settings
from app.db import connect
from tests.test_vector_store import _add_document, _reference, _run, _unit


@pytest.fixture(autouse=True)
def small_library(tmp_path, monkeypatch):
    from app import fts_index

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(settings, "vector_backend", "auto")
    monkeypatch.setattr(vector_table, "SMALL", 1)
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    vector_store.reset()
    yield
    vector_store.reset()
    db.reset_connection()


@pytest.fixture
def papers():
    rng = np.random.default_rng(25)
    made = {f"doc{n:02d}": _unit(rng, int(size)) for n, size in enumerate(np.maximum(1, rng.lognormal(3.2, 1.0, 30).astype(int)))}
    made["doc05"][:] = made["doc04"][0]  # the same words in two papers: equal vectors, many of them
    with connect() as conn:
        for doc, vectors in made.items():
            _add_document(conn, doc, vectors)
    return made


def _write_table() -> vector_table.Table:
    vector_table.reset()
    assert vector_table.build()
    return vector_table.current()


def _drop(doc: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM chunk_vectors WHERE document_id = ?", (doc,))
        conn.execute("DELETE FROM chunks WHERE document_id = ?", (doc,))


def _asked_in_the_index(monkeypatch) -> list[set[str]]:
    asked, real = [], vector_store._knn

    def knn(idx, q, limit, documents, wanted):
        asked.append(set(wanted))
        return real(idx, q, limit, documents, wanted)

    monkeypatch.setattr(vector_store, "_knn", knn)
    return asked


@pytest.mark.parametrize("seed", range(6))
def test_the_answer_is_the_exact_one_with_any_scope_and_any_change(papers, monkeypatch, seed):
    rng = np.random.default_rng(seed)
    asked = _asked_in_the_index(monkeypatch)
    _write_table()
    changed = sorted(rng.choice(sorted(papers), 4, replace=False))
    for doc in changed[:2]:  # read again: the same passage names, other vectors
        _drop(doc)
        papers[doc] = _unit(rng, len(papers[doc]))
        with connect() as conn:
            _add_document(conn, doc, papers[doc])
    _drop(changed[2])
    papers[changed[2]] = papers[changed[2]][:0]
    papers["new"] = _unit(rng, 40)
    with connect() as conn:
        _add_document(conn, "new", papers["new"])
    for share in (1.0, 0.7, 0.2):
        scope = {d for d in papers if rng.random() < share} or {"new"}
        for limit in (1, 30, 500):
            q = _unit(rng, 1)[0]
            got, want = _run(q, scope, limit), _reference(papers, q, scope, limit)
            assert [g["cosine"] for g in got] == pytest.approx([w[1] for w in want], abs=2e-6)
            assert {g["chunk_id"] for g in got if g["cosine"] > want[-1][1] + 1e-5} == {w[0] for w in want if w[1] > want[-1][1] + 1e-5}
            assert len({g["chunk_id"] for g in got}) == len(got) and all(g["chunk_id"].split(":")[0] in scope for g in got)
    allowed_there = {*changed[:2], "new"}
    assert asked and all(a <= allowed_there for a in asked), "only what changed is asked in the index"


def test_equal_passages_are_cut_the_same_way_as_in_the_index(papers):
    q = papers["doc04"][0]
    scope = set(papers)
    before = _run(q, scope, 5)
    _write_table()
    after = _run(q, scope, 5)
    assert [r["chunk_id"] for r in after] == sorted(r["chunk_id"] for r in after)
    assert [r["cosine"] for r in after] == pytest.approx([r["cosine"] for r in before], abs=1e-6)


def test_a_small_scope_and_a_library_without_a_table_go_to_the_index(papers, monkeypatch):
    asked = _asked_in_the_index(monkeypatch)
    q = papers["doc01"][0]
    _run(q, set(papers))
    assert asked == [set(papers)]
    _write_table()
    monkeypatch.setattr(vector_table, "SMALL", len(papers["doc01"]) + 1)
    _run(q, {"doc01"})
    assert asked[1:] == [{"doc01"}]


@pytest.mark.parametrize("fault", ["short", "other model", "other database", "no list", "null list", "no names"])
def test_a_table_that_cannot_be_trusted_is_not_read(papers, monkeypatch, fault):
    name = _write_table().name
    vector_table.reset()
    data, about = vector_table.folder() / f"{name}.f32", vector_table.folder() / f"{name}.json"
    if fault == "short":
        data.write_bytes(data.read_bytes()[:-4])
    elif fault == "no names":  # what a power cut may leave
        (vector_table.folder() / f"{name}.ids.npy").write_bytes(b"")
    elif fault == "null list":
        about.write_text("null", encoding="utf-8")
    elif fault == "no list":
        about.write_text("{", encoding="utf-8")
    elif fault == "other model":
        about.write_text(about.read_text(encoding="utf-8").replace(vector_table.embedding_tag(), "another"), encoding="utf-8")
    else:
        about.write_text(about.read_text(encoding="utf-8").replace("t.sqlite", "u.sqlite"), encoding="utf-8")
    assert vector_table.current() is None
    q = papers["doc02"][0]
    assert _run(q, set(papers))[0]["chunk_id"] == "doc02:c0"


def test_the_server_writes_it_anew_only_when_it_is_due(papers, monkeypatch):
    monkeypatch.setattr(vector_table, "BEHIND_ROWS", 30)
    q = papers["doc01"][0]
    _run(q, set(papers))
    assert not vector_table.folder().exists(), "a script never writes one"
    monkeypatch.setattr(live_guard, "is_server_process", lambda: True)
    monkeypatch.setattr(settings, "reading_process_enabled", False)
    threads = []
    real = vector_table.renew_in_background

    def renew(wanted):
        threads.append(real(wanted))

    monkeypatch.setattr(vector_table, "renew_in_background", renew)

    def ask() -> int:
        threads.clear()
        _run(q, set(papers))
        started = [t for t in threads if t is not None]
        for t in started:
            t.join(30)
        return len(started)

    assert ask() == 1
    first = vector_table.current().name
    monkeypatch.setattr(vector_table, "PAUSE_SECONDS", 0.0)
    assert ask() == 0, "level with the library"
    papers["new"] = _unit(np.random.default_rng(1), 400)
    with connect() as conn:
        _add_document(conn, "new", papers["new"])
    monkeypatch.setattr(vector_table, "PAUSE_SECONDS", 600.0)
    assert ask() == 0, "not again so soon"
    monkeypatch.setattr(vector_table, "PAUSE_SECONDS", 0.0)
    assert ask() == 1
    assert vector_table.current().name != first
    assert {p.name.split(".")[0] for p in vector_table.folder().iterdir()} == {vector_table.current().name}, "the old one is gone"


def test_a_table_that_cannot_be_written_costs_no_answer_and_leaves_nothing(papers, monkeypatch):
    monkeypatch.setattr(np, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        vector_table.build()
    assert list(vector_table.folder().iterdir()) == []


def test_what_a_killed_run_left_is_removed_and_a_table_being_written_stays(papers):
    first = _write_table().name
    left, busy = vector_table.folder() / "table-0-dead.f32.tmp", vector_table.folder() / "table-1-busy.f32.tmp"
    for path in (left, busy):
        path.write_bytes(b"x")
    os.utime(left, (1, 1))
    second = vector_table.build()
    assert not left.exists() and busy.exists()
    vector_table._sweep(second)
    assert busy.exists()
    assert {p.name.split(".")[0] for p in vector_table.folder().iterdir()} == {second, "table-1-busy"} and first != second


def test_a_damaged_vector_takes_no_place(papers, monkeypatch):
    with connect() as conn:
        conn.execute(
            "UPDATE chunk_vectors SET vector = ? WHERE chunk_id = 'doc03:c0'",
            (np.full(papers["doc03"].shape[1], np.nan, dtype=np.float32).tobytes(),),
        )
    good = {**papers, "doc03": papers["doc03"][1:]}
    q = papers["doc01"][0]
    want = pytest.approx([score for _, score in _reference(good, q, set(good), 30)], abs=2e-6)
    assert [r["cosine"] for r in _run(q, set(papers))] == want, "the index"
    assert _write_table().rows.sum() == sum(len(v) for v in good.values())
    asked = _asked_in_the_index(monkeypatch)
    got = _run(q, set(papers))
    assert [r["cosine"] for r in got] == want and "doc03:c0" not in {r["chunk_id"] for r in got}
    assert asked == [], "the paper is level: no new table is due for it"


def test_a_table_that_fails_while_asked_costs_no_answer(papers, monkeypatch):
    _write_table()
    monkeypatch.setattr(vector_table, "find", lambda *a: 1 / 0)
    assert _run(papers["doc02"][0], set(papers))[0]["chunk_id"] == "doc02:c0"
    assert vector_table.current() is None and vector_table.is_behind({"doc02": (1, 5)}), "not asked again; a new one is due"


def test_a_start_reads_the_table_ahead_and_a_library_without_one_is_no_fault(papers):
    assert vector_table.read_ahead() == 0
    table = _write_table()
    assert vector_table.read_ahead() > table.matrix.nbytes
    assert "search_table" in [name for name, _ in warmup.STEPS]

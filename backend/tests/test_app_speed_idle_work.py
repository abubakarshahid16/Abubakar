"""What the app does while nobody asks runs outside the server (24 Dec 2026: 561 drawings read line by line inside it kept one core busy
for hours and one query took 71 s to open)."""

from __future__ import annotations

import pytest

from app import acronyms, helper_process, live_guard, warmup
from app import pid_graph as G
from app import pid_graph_store as S
from tests.test_aim_method_helpers import open_aim_db
from tests.test_pid_graph import _paper, pid, scan, table


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv(live_guard.SERVER_ENV, live_guard.SERVER_VALUE)
    yield
    helper_process.READING.stop()
    helper_process.LOOKUP.stop()


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


@pytest.fixture
def drawing(aim_db, tmp_path, monkeypatch):
    from app import db, drawing_tags

    monkeypatch.setattr(db, "connect", lambda: aim_db)
    doc = _paper(aim_db, tmp_path, [pid, scan, table, pid], doc_class="P&ID")
    drawing_tags.on_indexed(doc)
    return doc


def _states(conn, doc):
    return {n: g.state for n, g in S.current_pages(conn, doc).items()}


READ = {1: G.READ, 2: G.NO_VECTORS, 3: G.NOT_PID, 4: G.READ}


def test_the_idle_reading_of_drawings_never_runs_in_the_server(
    server, aim_db, drawing, monkeypatch
):
    def here(*_a, **_k):
        raise AssertionError("a drawing page was read inside the server")

    monkeypatch.setattr(G, "raw_page", here)
    monkeypatch.setattr(G, "graph_of", here)
    assert S.backfill_one(aim_db) is True
    assert _states(aim_db, drawing) == READ
    assert S.backfill_one(aim_db) is False


def test_read_in_slices_gives_the_same_drawing(aim_db, drawing, monkeypatch):
    path = aim_db.execute(
        "SELECT stored_path FROM documents WHERE id = ?", (drawing,)
    ).fetchone()[0]
    whole = S.read_file(path)
    calls, real = [], S.read_slice

    def read_slice(*args):
        calls.append(args[1])
        return real(*args)

    monkeypatch.setattr(S, "read_slice", read_slice)
    assert S.read_file_apart(path) == whole and calls == [1]
    monkeypatch.setattr(S, "SLICE_SECONDS", 0.0)
    assert S.read_file_apart(path) == whole and calls[1:] == [1, 2, 3, 4]
    only = frozenset({2, 4})
    assert S.read_file_apart(path, only=only) == S.read_file(path, only=only)
    assert S.read_file_apart(path, start=3) == S.read_file(path, start=3)
    assert S.read_file_apart(path, max_seconds=0.0)[0::2] == (S.INTERRUPTED, 2)
    assert S.read_file_apart(path, paused=lambda: True)[:3] == (S.INTERRUPTED, {}, 1)
    assert S.read_file_apart(path + "x")[0].startswith("failed: ")


def test_a_page_whose_text_is_drawn_as_lines_is_recognised_outside_and_read_with_its_words(
    aim_db, drawing, monkeypatch
):
    path = aim_db.execute(
        "SELECT stored_path FROM documents WHERE id = ?", (drawing,)
    ).fetchone()[0]
    real = G.raw_page

    def without_text(page):
        raw = real(page)
        raw["kept"], raw["words"], raw["chars"] = raw["words"], [], 0
        return raw

    monkeypatch.setattr(G, "raw_page", without_text)
    monkeypatch.setattr(G, "MIN_VECTOR_ITEMS", 1)
    for answer in ([], None, [(100.0, 100.0, 140.0, 110.0, "TEXT")]):
        asked: list[int] = []

        def ocr_words(page_no, answer=answer, asked=asked):
            asked.append(page_no)
            return answer

        whole = S.read_file(path, ocr_words=ocr_words)
        first, asked[:] = list(asked), []
        assert first, "no page asked for recognition"
        assert S.read_file_apart(path, ocr_words=ocr_words) == whole and asked == first


def test_a_stopping_server_keeps_what_was_read_and_goes_on_after_the_start(
    aim_db, drawing, monkeypatch
):
    monkeypatch.setattr(S, "SLICE_SECONDS", 0.0)
    real, calls = helper_process.READING.run, []

    def run(fn, *args, **kwargs):
        calls.append(fn)
        if len(calls) == 3:
            raise helper_process.ServerStopping("the server is stopping")
        return real(fn, *args, **kwargs)

    monkeypatch.setattr(helper_process.READING, "run", run)
    assert S.backfill_one(aim_db) is True
    row = aim_db.execute(
        "SELECT state, next_page FROM pid_graph_reads WHERE document_id = ?", (drawing,)
    ).fetchone()
    assert row is not None and row[0] == S.READING and 1 < row[1] <= 4
    monkeypatch.setattr(helper_process.READING, "run", real)
    assert S.backfill_one(aim_db) is True and _states(aim_db, drawing) == READ


def test_the_warm_up_of_the_abbreviations_reads_no_text_in_the_server(
    server, aim_db, drawing, monkeypatch
):
    acronyms.reset_cache()
    with aim_db:
        aim_db.execute(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash, retrievable)"
            " VALUES ('c1', ?, 'f', 90, 1, 1, 'The Pressure Safety Valve (PSV) relieves.', 8, 'h', 1)",
            (drawing,),
        )

    def here(*_a, **_k):
        raise AssertionError("a document's text was read inside the server")

    monkeypatch.setattr(acronyms, "_harvest_text", here)
    warmup._acronyms()  # the step a start runs
    assert acronyms._doc_cache
    assert acronyms.warm_all() == 0
    assert "PSV" in acronyms.harvest(allowed_document_ids=frozenset({drawing}))
    acronyms.reset_cache()


def test_a_document_that_ends_the_helper_is_not_the_end_of_the_warm_up(
    aim_db, drawing, monkeypatch
):
    acronyms.reset_cache()
    monkeypatch.setattr(acronyms, "_signatures", lambda *_a: {"a": 1, "b": 2})
    real = acronyms._build_document_map

    def build(doc_id, key, *, apart=False):
        if doc_id == "a":
            raise helper_process.HelperStopped("ended")
        return real(doc_id, key)

    monkeypatch.setattr(acronyms, "_build_document_map", build)
    assert acronyms.warm_all() == 1
    acronyms.reset_cache()


def test_a_file_without_pages_is_read_and_done(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "read_slice", lambda _p, n, *_a: ({}, n, 0, False))
    assert S.read_file_apart(tmp_path / "x.pdf") == (G.READ, {}, 1, 0)


@pytest.mark.parametrize("step", [1, 3])
def test_a_document_that_ends_the_reading_process_waits_an_hour_and_keeps_its_pages(
    aim_db, drawing, monkeypatch, step
):
    """`step` 1: while its pages are chosen; 3: at its third page."""
    monkeypatch.setattr(S, "SLICE_SECONDS", 0.0)
    monkeypatch.setattr(S, "_BACK_OFF", {})
    monkeypatch.setattr(
        "app.aim_review.pid_pages._drawing_paper", lambda *_a: step != 1
    )
    real, calls = helper_process.READING.run, []

    def run(fn, *args, **kwargs):
        calls.append(fn)
        if len(calls) == step:
            raise helper_process.HelperStopped("ended")
        return real(fn, *args, **kwargs)

    monkeypatch.setattr(helper_process.READING, "run", run)
    assert S.backfill_one(aim_db) is True and drawing in S._BACK_OFF
    assert S.backfill_one(aim_db) is False and len(calls) == step  # not again at once
    kept = aim_db.execute(
        "SELECT COUNT(*) FROM pid_graph_pages WHERE document_id = ?", (drawing,)
    ).fetchone()[0]
    assert kept == step - 1
    S._BACK_OFF.clear()
    assert S.backfill_one(aim_db) is True and _states(aim_db, drawing) == READ

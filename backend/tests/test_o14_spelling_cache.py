"""The spelling candidates of a search are read once per state of the keyword index, not once per document (2 Dec 2026).

A technical query searches every contract on its own; the term list (fts5vocab, ONE list for the whole index) was keyed by document, so it
was re-read, and `difflib` re-run over it, for every contract: about three quarters of the evidence time. Now the list is keyed by the
whole index's state and each word's candidates are remembered for that list. The answer is unchanged: every candidate is still checked
against the caller's scope before it is offered (B12), and a change to the index reads the list again. Invented documents only."""

from __future__ import annotations

import difflib

import pytest

from app import db, fts_index
from app.config import settings


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    fts_index.reset_vocabulary_cache()
    yield
    fts_index.reset_vocabulary_cache()
    db.reset_connection()


def _add(rows: list[tuple[str, str, str]]) -> None:
    conn = db.connect()
    conn.executemany(
        "INSERT INTO chunks_fts (text, section, filename, chunk_id, document_id) VALUES (?, 'Body', ?, ?, ?)",
        [(text, f"{doc}.pdf", chunk, doc) for doc, chunk, text in rows],
    )
    conn.commit()


def _counting(monkeypatch) -> dict:
    calls = {"difflib": 0}
    real_close = difflib.get_close_matches

    def close(*a, **k):
        calls["difflib"] += 1
        return real_close(*a, **k)

    monkeypatch.setattr(fts_index.difflib, "get_close_matches", close)
    return calls


def test_one_term_list_and_one_difflib_run_serve_every_document(monkeypatch):
    _add(
        [
            (
                f"part{n}",
                f"c{n}",
                f"Galvanising of the skid number {n} follows the procedure.",
            )
            for n in range(6)
        ]
    )
    calls = _counting(monkeypatch)
    found = [
        fts_index.spelling_corrections(
            "galvanisng skid", f"part{n}", allowed_document_ids=frozenset({f"part{n}"})
        )
        for n in range(6)
    ]
    assert (
        found == [{"galvanisng": "galvanising"}] * 6
    )  # the same answer for every document
    assert (
        calls["difflib"] == 1
    )  # the candidates of the word were found once, not once per document
    assert len(fts_index._vocab_cache) == 1


def test_cached_candidates_are_still_checked_against_each_callers_scope():
    """B12 with a warm cache: the candidates found for a caller who may read the document are never offered to one who may not."""
    _add(
        [
            ("open", "o1", "Structural steel members shall be painted."),
            ("secret", "s1", "Hydroprocessing reactor internals."),
        ]
    )
    assert fts_index.spelling_corrections(
        "hydroprocesing", allowed_document_ids=frozenset({"secret"})
    ) == {"hydroprocesing": "hydroprocessing"}
    assert fts_index._close_cache  # warm
    assert (
        fts_index.spelling_corrections(
            "hydroprocesing", allowed_document_ids=frozenset({"open"})
        )
        == {}
    )


def test_a_change_to_the_index_reads_the_term_list_again(monkeypatch):
    _add([("a", "a1", "Epoxy primer for the external surfaces.")])
    assert (
        fts_index.spelling_corrections(
            "polyurethan", allowed_document_ids=frozenset({"a", "b"})
        )
        == {}
    )
    _add(
        [("b", "b1", "Polyurethane topcoat over the primer.")]
    )  # a new passage: the index changed
    assert fts_index.spelling_corrections(
        "polyurethan", allowed_document_ids=frozenset({"a", "b"})
    ) == {"polyurethan": "polyurethane"}


def test_the_cache_is_bounded(monkeypatch):
    _add([("a", "a1", "Galvanising and painting of the structural members.")])
    monkeypatch.setattr(fts_index, "CLOSE_CACHE_MAX", 3)
    for word in ("galvanisinq", "paintinq", "structurel", "membres", "galvanizing"):
        fts_index.spelling_corrections(word, allowed_document_ids=frozenset({"a"}))
    assert len(fts_index._close_cache) <= 3


def test_re_indexing_the_last_document_with_the_same_passage_count_reads_the_list_again():
    """Review of #2083: delete-and-insert of the newest document keeps (COUNT, MAX(id)); indexing a document now empties the caches."""
    conn = db.connect()
    with conn:
        conn.execute(
            "INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, status, uploaded_at) "
            "VALUES ('b', 'b.pdf', 'shab', 1, '/tmp/b.pdf', 'ready', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, section, kind, text, token_count, "
            "content_hash, retrievable) VALUES ('b1', 'b', 'b.pdf', 0, 1, 1, 'Body', 'prose', 'Epoxy primer.', 2, 'h1', 1)"
        )
    fts_index.index_document("b")
    assert fts_index.spelling_corrections("polyurethan", allowed_document_ids=frozenset({"b"})) == {}
    with conn:
        conn.execute("UPDATE chunks SET text = 'Polyurethane topcoat.' WHERE id = 'b1'")
    fts_index.index_document("b")  # same passage count, re-indexed in place
    assert fts_index.spelling_corrections("polyurethan", allowed_document_ids=frozenset({"b"})) == {
        "polyurethan": "polyurethane"
    }

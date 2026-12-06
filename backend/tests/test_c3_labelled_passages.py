"""Owner C.3 (6 Dec 2026): what search used to leave out is searchable, LABELLED - except genuine duplicates.

"Remove unnecessary search restrictions while preserving privacy, access controls, benchmark exclusions and genuine
duplicate handling." A contents page, front matter, a header, a short fragment or a loose table piece is
`retrievable = 2` (`chunker.LABELLED`): the library search finds it in its own keyword table and shows it APART from
its hits, each with its label. Body text (1) and every reader of it are unchanged; a genuine duplicate stays 0; the
caller's scope is the same scope as the hits. All values here are invented.
"""

from types import SimpleNamespace

import pytest

from app import chunker, db, fts_index, metrics, search
from app.config import settings

NOW = "2026-12-06T00:00:00Z"


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    monkeypatch.setattr(search, "SEARCH_CACHE_SECONDS", 0)
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    yield
    db.reset_connection()


def _doc(conn, doc_id: str) -> None:
    conn.execute(
        "INSERT INTO documents (id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at)"
        " VALUES (?,?,?,1,'/tmp/x','ready',3,?)", (doc_id, f"{doc_id}.pdf", f"sha-{doc_id}", NOW))


def _chunk(conn, doc_id, ordinal, kind, text, retrievable, flags=None, section="4.2"):
    conn.execute(
        "INSERT INTO chunks (id,document_id,filename,ordinal,page_start,page_end,section,kind,text,token_count,"
        "content_hash,retrievable,quality_flags) VALUES (?,?,?,?,1,1,?,?,?,5,?,?,?)",
        (f"{doc_id}-c{ordinal}", doc_id, f"{doc_id}.pdf", ordinal, section, kind, text, f"h{ordinal}",
         retrievable, flags))


def _library(retrievable_for_old: int = chunker.LABELLED):
    """Doc A (readable): body text, a contents line, a short fragment, a genuine duplicate. Doc B: a contents line
    that names the same invented tag, and the caller may NOT read B."""
    with db.connect() as conn:
        for d in ("docA", "docB"):
            _doc(conn, d)
        _chunk(conn, "docA", 0, "prose", "The casing of pump ZX-900 shall be cast steel throughout.", 1)
        _chunk(conn, "docA", 1, "toc", "7.3 Gasket ZQ-41 replacement ........ 12", retrievable_for_old, section=None)
        _chunk(conn, "docA", 2, "prose", "Gasket ZQ-41", retrievable_for_old, "no_clause(longest=2<3)")
        _chunk(conn, "docA", 3, "prose", "The casing of pump ZX-900 shall be cast steel throughout.", 0, "duplicate_of=0")
        _chunk(conn, "docB", 0, "toc", "2.1 Gasket ZQ-41 storage ........ 4", retrievable_for_old, section=None)
    for d in ("docA", "docB"):
        fts_index.index_document(d)


# ---------------------------------------------------------------- the rule


def _block(kind, text, section="1"):
    return SimpleNamespace(kind=kind, text=text, section=section)


def test_body_is_the_old_rule_and_a_genuine_duplicate_stays_out():
    chunks = [_block("prose", "body"), _block("prose", "body"), _block("toc", "1 Scope .... 3"),
              _block("toc", "1 Scope .... 3"), _block("table", "x"), _block("header_footer", "   "),
              _block("tracked_change", "a change")]
    quality = {id(c): {"ok": True} for c in chunks}
    quality[id(chunks[4])] = {"ok": False}
    values = chunker.retrievable_values(chunks, quality, chunker.duplicate_of(chunks))
    # body, its duplicate, a contents line, the same contents line again, a failed table piece, an empty header, a kind
    # no label describes
    assert values == [1, 0, 2, 0, 2, 0, 0]


@pytest.mark.parametrize("kind, flags, label", [
    ("toc", None, "contents page"),
    ("frontmatter", None, "front matter"),
    ("header_footer", None, "page header or footer"),
    ("prose", "no_clause(longest=2<3)", "short fragment"),
    ("table", "not_a_table:no_label_or_header", "loose table piece"),
    ("prose", "unsupported_script: language not supported", "text in a script the reader cannot check"),
    ("prose", "duplicate_of=3", None),
    ("prose", None, None),
])
def test_one_label_per_reason(kind, flags, label):
    assert chunker.search_label(kind, flags) == label


# ---------------------------------------------------------------- the index and the search


def test_the_body_index_holds_body_text_only_and_the_labelled_table_the_rest():
    _library()
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0] == 1
    assert {r[0] for r in conn.execute(f"SELECT chunk_id FROM {fts_index.LABELLED_TABLE}")} == {
        "docA-c1", "docA-c2", "docB-c0"}


def test_keyword_search_reads_the_labelled_table_only_when_asked_and_only_in_scope():
    _library()
    scope = frozenset({"docA"})
    assert fts_index.search("ZQ-41", allowed_document_ids=scope) == []          # body: as before, nothing
    found = fts_index.search("ZQ-41", allowed_document_ids=scope, labelled=True)
    assert {h["chunk_id"] for h in found} == {"docA-c1", "docA-c2"}             # never docB's
    assert fts_index.search("ZQ-41", allowed_document_ids=frozenset(), labelled=True) == []


def test_search_shows_labelled_passages_apart_and_leaves_the_hits_as_they_were():
    _library()
    scope = frozenset({"docA"})
    plain = search.search("pump casing ZX-900", rerank=False, dense=False, allowed_document_ids=scope)
    both = search.search("pump casing ZX-900", rerank=False, dense=False, allowed_document_ids=scope, labelled=True)
    assert [h["chunk_id"] for h in both["hits"]] == [h["chunk_id"] for h in plain["hits"]] == ["docA-c0"]
    assert "labelled_passages" not in plain

    found = search.search("gasket ZQ-41", rerank=False, dense=False, allowed_document_ids=scope, labelled=True)
    assert found["hits"] == []
    assert {(p["chunk_id"], p["label"]) for p in found["labelled_passages"]} == {
        ("docA-c1", "contents page"), ("docA-c2", "short fragment")}
    assert all(p["document_id"] in scope for p in found["labelled_passages"])


def test_a_document_the_caller_may_not_read_never_shows_a_labelled_passage():
    _library()
    found = search.search("gasket ZQ-41", rerank=False, dense=False,
                          allowed_document_ids=frozenset({"docA"}), labelled=True)
    assert "docB" not in {p["document_id"] for p in found["labelled_passages"]}
    none = search.search("gasket ZQ-41", rerank=False, dense=False, allowed_document_ids=frozenset(), labelled=True)
    assert none["labelled_passages"] == []


def test_a_row_no_longer_labelled_is_not_shown_from_a_stale_index_row():
    _library()
    with db.connect() as conn:
        conn.execute("UPDATE chunks SET retrievable = 0 WHERE id = 'docA-c2'")
    found = search.search("gasket ZQ-41", rerank=False, dense=False,
                          allowed_document_ids=frozenset({"docA"}), labelled=True)
    assert {p["chunk_id"] for p in found["labelled_passages"]} == {"docA-c1"}


def test_deleting_a_document_clears_its_labelled_rows_too():
    _library()
    with db.connect() as conn:
        fts_index.delete_document_rows(conn, "docA")
    conn = db.connect()
    assert conn.execute(f"SELECT COUNT(*) FROM {fts_index.LABELLED_TABLE} WHERE document_id='docA'").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE document_id='docA'").fetchone()[0] == 0


# ---------------------------------------------------------------- the stored library and the counts


def test_relabel_stored_moves_only_left_out_passages_and_never_body_text():
    _library(retrievable_for_old=0)          # chunked before labelled passages existed
    with db.connect() as conn:
        # an older chunking kept a body duplicate as body text: counted, never written
        _chunk(conn, "docA", 4, "prose", "The casing of pump ZX-900 shall be cast steel throughout.", 1)
        result = chunker.relabel_stored(conn, "docA")
    conn = db.connect()
    got = dict(conn.execute("SELECT id, retrievable FROM chunks WHERE document_id='docA'").fetchall())
    assert got == {"docA-c0": 1, "docA-c1": 2, "docA-c2": 2, "docA-c3": 0, "docA-c4": 1}
    assert result["changed"] == 2 and result["body_rows_today_differs"] == 1
    with db.connect() as conn:
        assert chunker.relabel_stored(conn, "docA")["changed"] == 0           # idempotent
    assert fts_index.index_labelled(conn, ["docA"]) == 2


def test_the_dashboard_counts_labelled_apart_and_excluded_is_the_duplicates():
    _library()
    with db.connect() as conn:  # what chunking writes: the body count
        conn.execute("UPDATE documents SET chunk_count = 1, chunk_count_total = 4 WHERE id = 'docA'")
        conn.execute("UPDATE documents SET chunk_count = 0, chunk_count_total = 1 WHERE id = 'docB'")
    corpus = metrics.corpus(None)
    assert (corpus["chunks_total"], corpus["chunks_retrievable"], corpus["chunks_searchable_labelled"],
            corpus["chunks_excluded"]) == (5, 1, 3, 1)   # the one left out is the genuine duplicate

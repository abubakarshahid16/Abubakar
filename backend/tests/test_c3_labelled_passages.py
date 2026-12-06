"""Owner C.3 (6 Dec 2026): what search used to leave out is searchable, LABELLED - except genuine duplicates.

"Remove unnecessary search restrictions while preserving privacy, access controls, benchmark exclusions and genuine
duplicate handling." A contents page, front matter, a header, a short fragment or a loose table piece is
`retrievable = 2` (`chunker.LABELLED`): the library search finds it in its own keyword table and shows it APART from
its hits, each with its label. Body text (1) and every reader of it are unchanged; a genuine duplicate stays 0; the
caller's scope is the same scope as the hits. All values here are invented.
"""

import sqlite3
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


# ---------------------------------------------------------------- the route the Ctrl-K palette reads, and the scope's exclusions


def _held_and_attachment(monkeypatch):
    """docC is held out of search (the strict benchmark hold), docD an unfiled technical-query attachment; both carry a labelled
    contents line naming the invented tag. The scope's own two sources report them, as on a live library."""
    from app import correspondence_store, technical_queries

    with db.connect() as conn:
        for d in ("docC", "docD"):
            _doc(conn, d)
            _chunk(conn, d, 0, "toc", f"9.9 Gasket ZQ-41 {d} ........ 2", chunker.LABELLED, section=None)
    for d in ("docC", "docD"):
        fts_index.index_document(d)
    monkeypatch.setattr(correspondence_store, "held_out_ids", lambda conn: frozenset({"docC"}))
    monkeypatch.setattr(technical_queries, "unfiled_attachment_ids", lambda conn: frozenset({"docD"}))


def test_the_search_route_returns_labelled_passages_in_scope_only(monkeypatch):
    """The reviewer's must-fix: /api/search's response model kept `labelled_passages`, so the palette receives them."""
    from fastapi.testclient import TestClient

    from app import access
    from app.main import app

    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    _library()
    _held_and_attachment(monkeypatch)
    body = TestClient(app).get("/api/search", params={"q": "gasket ZQ-41", "mode": "keyword", "rerank": "false"})
    assert body.status_code == 200
    got = body.json()["labelled_passages"]
    assert {(p["chunk_id"], p["label"]) for p in got} == {
        ("docA-c1", "contents page"), ("docA-c2", "short fragment"), ("docB-c0", "contents page")}
    assert {p["document_id"] for p in got}.isdisjoint({"docC", "docD"})   # held out, unfiled attachment: never
    one = TestClient(app).get("/api/search", params={"q": "gasket ZQ-41", "mode": "keyword", "rerank": "false",
                                                     "document_id": "docA"}).json()["labelled_passages"]
    assert {p["document_id"] for p in one} == {"docA"}


def test_a_held_out_document_and_an_unfiled_attachment_never_show_a_labelled_passage(monkeypatch):
    from app import access

    _library()
    _held_and_attachment(monkeypatch)
    scope = access.unrestricted_scope()
    assert {"docC", "docD"}.isdisjoint(scope.allowed_document_ids)
    found = search.search("gasket ZQ-41", rerank=False, dense=False, allowed_document_ids=scope.allowed_document_ids,
                          labelled=True)
    assert {p["document_id"] for p in found["labelled_passages"]} == {"docA", "docB"}


def test_apply_finishes_the_labelled_index_even_when_an_earlier_run_stopped_before_it():
    """A run that relabelled the chunks but stopped before writing the labelled keyword rows is finished by the next run, which finds
    nothing left to relabel."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "label_searchable_passages", Path(__file__).resolve().parents[2] / "scripts" / "label_searchable_passages.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    _library(retrievable_for_old=0)
    conn = db.connect()
    with conn:
        for d in ("docA", "docB"):
            chunker.relabel_stored(conn, d)            # the first run's first transaction ...
    assert conn.execute(f"SELECT COUNT(*) FROM {fts_index.LABELLED_TABLE}").fetchone()[0] == 0   # ... and it stopped here
    result = script.apply(conn)
    assert result["chunks_changed"] == 0 and result["labelled_keyword_rows_written"] == 3
    assert result["dense_index"] == "unchanged: no document changed"
    assert {r[0] for r in conn.execute(f"SELECT chunk_id FROM {fts_index.LABELLED_TABLE}")} == {"docA-c1", "docA-c2", "docB-c0"}


def _script():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "label_searchable_passages", Path(__file__).resolve().parents[2] / "scripts" / "label_searchable_passages.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def test_apply_says_the_dense_index_rebuilds_once_and_the_documents_get_a_new_token():
    script = _script()
    _library(retrievable_for_old=0)
    conn = db.connect()
    token = lambda d: conn.execute("SELECT token FROM vector_generation WHERE document_id = ?", (d,)).fetchone()[0]  # noqa: E731
    before = {d: token(d) for d in ("docA", "docB")}
    result = script.apply(conn)
    assert result["documents_changed"] == 2 and result["dense_index"] == script.DENSE_NOTE
    assert "nothing is re-embedded" in script.DENSE_NOTE
    assert all(token(d) != before[d] for d in before)        # the trigger gave each changed document a new token


def _live_shaped(tmp_path):
    path = tmp_path / "backend" / "data" / "rag_intelligence.sqlite"   # the live path's shape (`live_guard.is_live_shaped`)
    path.parent.mkdir(parents=True)
    sqlite3.connect(path).close()
    return path


def test_apply_on_the_live_database_is_refused_while_the_server_runs(tmp_path, monkeypatch, capsys):
    from app import live_guard

    script = _script()
    path = _live_shaped(tmp_path)
    before = path.read_bytes()
    monkeypatch.setattr(script, "server_running", lambda: "something is listening on port 8000")
    monkeypatch.setattr(live_guard, "prepare_live_write", lambda *a, **k: pytest.fail("no backup, no write while the server runs"))
    assert script.main(["--db", str(path), "--apply"]) == 2
    said = capsys.readouterr().err
    assert "Not applied: the app's server is running (something is listening on port 8000)" in said
    assert "Nothing was changed." in said and path.read_bytes() == before


def test_apply_on_the_live_database_goes_on_to_the_backup_when_the_server_is_stopped(tmp_path, monkeypatch):
    from app import live_guard

    script = _script()
    path = _live_shaped(tmp_path)
    called = []

    def backup_first(p, *, reason):
        called.append(reason)
        raise RuntimeError("stop here: the backup is the next step")

    monkeypatch.setattr(script, "server_running", lambda: None)
    monkeypatch.setattr(live_guard, "prepare_live_write", backup_first)
    with pytest.raises(RuntimeError, match="stop here"):
        script.main(["--db", str(path), "--apply"])
    assert called and "owner C.3" in called[0]


@pytest.mark.parametrize("listener, process, error, codes, said", [
    ("4711\n", "", None, None, "something is listening on port 8000"),
    ("", "4712\n", None, None, "a run.py process is running"),
    ("", "", None, None, None),
    (None, None, OSError("no such tool"), None, "it could not be checked whether the server is running (lsof did not run)"),
    # an exit code other than 0 (found) or 1 (nothing found) is a check that failed: counted as up (the #2156 review)
    ("", "", None, {"lsof": 2}, "it could not be checked whether the server is running (lsof did not run)"),
    ("", "", None, {"pgrep": 3}, "it could not be checked whether the server is running (pgrep did not run)"),
])
def test_the_server_check_reads_the_listener_and_the_process_and_counts_a_failed_check_as_up(monkeypatch, listener, process,
                                                                                             error, codes, said):
    script = _script()
    asked = []

    def fake_run(command, **_kw):
        asked.append(command)
        if error:
            raise error
        out = listener if command[0] == "lsof" else process
        return SimpleNamespace(stdout=out, returncode=(codes or {}).get(command[0], 0 if out else 1))

    monkeypatch.setattr(script.subprocess, "run", fake_run)
    assert script.server_running() == said
    # the listener on ANY address: a server bound to 0.0.0.0 is found too (no host in the pattern; the #2156 review)
    assert "-iTCP:8000" in asked[0] and not any("@" in part for part in asked[0])

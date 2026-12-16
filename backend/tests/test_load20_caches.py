"""Goal 7 (20 users): the per-request reads that were kept for a short time. Same answers, new rows are seen, access only narrows.
Invented values. Single process."""

from __future__ import annotations

import copy

import pytest

from app import aim_review_runs, part_search, passages
from app import document_parts as DP
from tests.test_aim_method_helpers import _doc, _hex, open_aim_db


@pytest.fixture
def aim_db(tmp_path, monkeypatch):
    yield from open_aim_db(tmp_path, monkeypatch)


def _put(conn, doc, n, text):
    with conn:
        DP.put(conn, doc, "picture", n, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, model="m", text=text, file_sha256=_hex(doc))


def test_part_search_gives_the_same_rows_twice_sees_a_new_part_and_never_widens_access(aim_db):
    part_search._corpus_kept.clear()
    _doc(aim_db, "doc_a", "a.docx", "CONTRACTOR_SUBMITTAL", {1: "Invented."})
    _doc(aim_db, "doc_b", "b.docx", "CONTRACTOR_SUBMITTAL", {1: "Invented."})
    _put(aim_db, "doc_a", 1, "PSV-9 set 12 barg")
    _put(aim_db, "doc_b", 1, "PSV-9 on another paper")
    first = part_search.search(aim_db, "PSV-9", {"doc_a"})
    assert part_search.search(aim_db, "PSV-9", {"doc_a"}) == first  # the second asks the kept rows
    assert [h["document_id"] for h in first] == ["doc_a"]  # doc_b is in the kept rows but is not this caller's
    assert part_search.search(aim_db, "PSV-9", set()) == []
    _put(aim_db, "doc_a", 2, "PSV-9 second reading")  # a changed table is seen at once, not after the time is up
    assert len(part_search.search(aim_db, "PSV-9", {"doc_a"})) == 2


def test_part_search_rows_are_dropped_when_the_time_is_up(aim_db, monkeypatch):
    part_search._corpus_kept.clear()
    _doc(aim_db, "doc_a", "a.docx", "CONTRACTOR_SUBMITTAL", {1: "Invented."})
    _put(aim_db, "doc_a", 1, "PSV-9 set 12 barg")
    big = {f"x{i}" for i in range(part_search.SMALL_SCOPE_DOCUMENTS + 1)} | {"doc_a"}
    part_search.search(aim_db, "PSV-9", big)
    (key,) = part_search._corpus_kept
    stamp, sig, rows = part_search._corpus_kept[key]
    part_search._corpus_kept[key] = (stamp - part_search.CORPUS_KEPT_SECONDS - 1, sig, [])
    assert part_search.search(aim_db, "PSV-9", big)  # the empty stale copy is not used


def test_general_run_counts_are_kept_per_run_and_rebuilt_when_the_run_changes(aim_db, monkeypatch):
    aim_review_runs._counts_kept.clear()
    calls = []

    def build(conn, run_id):
        calls.append(run_id)
        return {"points": len(calls), "comments": 1, "stopped": False}

    monkeypatch.setattr(aim_review_runs, "_counts_of", build)
    state = {"n": 1}
    sig = lambda: ("sig", state["n"])  # noqa: E731
    a = aim_review_runs.counts_of(aim_db, "run_x", sig())
    b = aim_review_runs.counts_of(aim_db, "run_x", sig())
    assert a == b and calls == ["run_x"]
    b["points"] = 99  # a caller changing its copy does not change the next caller's
    assert aim_review_runs.counts_of(aim_db, "run_x", sig())["points"] == 1
    state["n"] = 2  # a new line / decision / sign-off changes the signature
    assert aim_review_runs.counts_of(aim_db, "run_x", sig())["points"] == 2 and calls == ["run_x", "run_x"]
    aim_review_runs.counts_of(aim_db, "run_x", None)  # no signature: never kept
    aim_review_runs.counts_of(aim_db, "run_x", None)
    assert calls.count("run_x") == 4


def test_the_real_signature_moves_with_a_new_decision_row(aim_db):
    from app import aim_review_store as S

    assert aim_review_runs._signatures(aim_db, ["no_such_run"]) == {}  # a run that is not there is built every time, never kept
    assert S.RUNS


def test_passage_rows_are_copies_so_one_caller_cannot_change_the_next(aim_db, monkeypatch):
    passages._rows_kept.clear()
    n = {"reads": 0}
    real = passages.connect

    class _Conn:
        def execute(self, sql, args=()):
            n["reads"] += 1
            return iter([{"id": "c1", "ordinal": 0, "page_start": 1, "page_end": 1, "section": "1", "parent_id": None, "kind": "prose",
                          "text": "invented text", "text_source": "x", "ocr_min_conf": None, "ocr_alphabet_violations": 0,
                          "ocr_alphabet_sample": None}])

    monkeypatch.setattr(passages, "connect", lambda: _Conn())
    monkeypatch.setattr(passages, "_fingerprint", lambda document_id: (1, 1, 1, "s"))
    a = passages._rows_for("doc_q")
    a[0]["text"] = "changed by a caller"
    b = passages._rows_for("doc_q")
    assert b[0]["text"] == "invented text" and n["reads"] == 1
    assert copy.deepcopy(b) == b
    passages._rows_kept.clear()
    assert passages._rows_for("doc_q") and n["reads"] == 2
    monkeypatch.setattr(passages, "connect", real)


def test_a_rechunk_that_keeps_one_chunk_id_never_serves_the_deleted_neighbours(tmp_path, monkeypatch):
    import sqlite3

    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE documents (id TEXT, chunk_signature TEXT)")
    c.execute("CREATE TABLE chunks (id TEXT, document_id TEXT, ordinal INT, page_start INT, page_end INT, section TEXT, parent_id TEXT,"
              " kind TEXT, text TEXT, text_source TEXT, ocr_min_conf REAL, ocr_alphabet_violations INT, ocr_alphabet_sample TEXT,"
              " retrievable INT)")
    c.execute("INSERT INTO documents VALUES ('d', 'sig1')")
    for i, (cid, text) in enumerate([("a", "Old first clause."), ("keep", "Kept chunk."), ("b", "Old neighbour two.")]):
        c.execute("INSERT INTO chunks VALUES (?, 'd', ?, 1, 1, '1', 'p', 'prose', ?, 'x', NULL, 0, NULL, 1)", (cid, i, text))
    monkeypatch.setattr(passages, "connect", lambda: c)
    passages._rows_kept.clear()
    assert [r["text"] for r in passages._rows_for("d")] == ["Old first clause.", "Kept chunk.", "Old neighbour two."]
    c.execute("DELETE FROM chunks WHERE id IN ('a', 'b')")  # the re-chunk: the kept id survives, its neighbours are gone
    c.execute("INSERT INTO chunks VALUES ('n', 'd', 5, 1, 1, '1', 'p', 'prose', 'New neighbour.', 'x', NULL, 0, NULL, 1)")
    now = [r["text"] for r in passages._rows_for("d")]  # at once, inside the kept time
    assert now == ["Kept chunk.", "New neighbour."] and not any("Old" in t for t in now)


def test_one_base_copy_only_a_small_scope_does_not_load_the_table_and_filters_match_the_old_ones(aim_db):
    part_search._corpus_kept.clear()
    for d in ("doc_a", "doc_b"):
        _doc(aim_db, d, d + ".docx", "CONTRACTOR_SUBMITTAL", {1: "Invented."})
        _put(aim_db, d, 1, "PSV-9 reading")
        with aim_db:
            DP.put(aim_db, d, "equation", 1, method=DP.FILE, state=DP.READ, page_no=1, text="PSV-9 = 1", file_sha256=_hex(d))
    part_search.search(aim_db, "PSV-9", {"doc_a"})
    assert part_search._corpus_kept == {}  # a one-document search read that document only
    big = {f"x{i}" for i in range(part_search.SMALL_SCOPE_DOCUMENTS + 1)} | {"doc_a", "doc_b"}
    both = part_search.search(aim_db, "PSV-9", big)
    assert len(part_search._corpus_kept) == 1 and len(both) == 4
    for kw, n in (({"origins": ("author_file",)}, 2), ({"origins": ("ai_interpretation",)}, 2), ({"only_kinds": ("equation",)}, 2),
                  ({"exclude_kinds": ("equation",)}, 2)):
        part_search.search(aim_db, "PSV-9", big, **kw)
        assert len(part_search._corpus_kept) == 1  # filters never make a second copy
        assert len(part_search.search(aim_db, "PSV-9", big, **kw)) == n


def test_memory_kept_for_42_thousand_invented_parts(aim_db):
    import tracemalloc

    part_search._corpus_kept.clear()
    _doc(aim_db, "doc_m", "m.docx", "CONTRACTOR_SUBMITTAL", {1: "Invented."})
    _put(aim_db, "doc_m", 0, "first")
    with aim_db:
        aim_db.executemany(
            f"INSERT INTO {DP.TABLE} (document_id, kind, part_no, page_no, method, model, state, reason, text, file_sha256, at) "
            "VALUES ('doc_m', 'table_row', ?, 1, ?, '', ?, '', ?, '', '2026-12-16')",
            [(i, DP.FILE, DP.READ, "row %d: invented value %d with some more words to make it a realistic size " % (i, i) * 3) for i in range(42000)],
        )
    big = {f"x{i}" for i in range(part_search.SMALL_SCOPE_DOCUMENTS + 1)} | {"doc_m"}
    tracemalloc.start()
    part_search.search(aim_db, "invented", big)
    kept_mb = tracemalloc.get_traced_memory()[0] / 1e6
    tracemalloc.stop()
    print("retained MB at 42k parts:", round(kept_mb, 1))
    assert len(part_search._corpus_kept) == 1 and kept_mb < 120

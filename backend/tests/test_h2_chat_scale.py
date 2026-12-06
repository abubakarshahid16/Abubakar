"""Twenty engineers at once: the search result cache, the re-ranker's two run slots, and a chat comparison of twenty papers.

Invented values only. The cache is never shared across readable scopes (CLAUDE.md rule 5) and never served after the library changed.
"""

import queue
import threading
import time

import pytest

from app import chat_documents_compare as cdc, db, reranker, search
from app.config import settings


@pytest.fixture()
def private_database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "scale.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def add_chunk(doc_id: str, n: int, text: str = "Rated flow 100 m3/h") -> None:
    conn = db.connect()
    with conn:
        conn.execute(
            """INSERT OR IGNORE INTO documents (id, filename, sha256, size_bytes, stored_path, uploaded_at, status, chunk_count_total, page_count)
               VALUES (?, ?, ?, 1, ?, '2026-12-01T00:00:00Z', 'ready', 1, 1)""",
            (doc_id, f"{doc_id}.pdf", f"sha-{doc_id}", f"{doc_id}.pdf"))
        conn.execute(
            """INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)
               VALUES (?, ?, ?, ?, 1, 1, ?, 10, ?)""",
            (f"{doc_id}-{n}", doc_id, f"{doc_id}.pdf", n, text, f"h-{doc_id}-{n}"))


@pytest.fixture()
def counted(private_database, monkeypatch):
    calls = []

    def fake(question, limit=10, candidates=None, document_id=None, rerank=True, dense=True, *, allowed_document_ids,
             progress_id=None, soft_identifiers=(), rerank_candidates=None, labelled=False):
        calls.append((question, allowed_document_ids))
        return {"query": question, "hits": [{"chunk_id": f"c{len(calls)}", "score": 1.0}], "total": 1}

    monkeypatch.setattr(search, "_search", fake)
    add_chunk("d1", 0)
    return calls


# ------------------------------------------------------------------ the result cache


def test_a_repeated_identical_search_is_served_from_the_cache(counted):
    scope = frozenset({"d1"})
    first = search.search("Rated  flow?", allowed_document_ids=scope)
    again = search.search("Rated flow?", allowed_document_ids=scope)  # same words, spacing aside
    assert len(counted) == 1
    assert again["hits"] == first["hits"] and again["cached"] is True and "cached" not in first
    assert again["query"] == "Rated flow?"  # the reader is shown what they typed


def test_a_re_index_with_the_same_row_numbers_and_count_is_a_miss(counted):
    scope = frozenset({"d1"})
    search.search("rated flow", allowed_document_ids=scope)
    with db.connect() as conn:  # the same chunk deleted and written again with other text: same rowid slot, same count
        conn.execute("DELETE FROM chunks WHERE document_id = 'd1'")
    add_chunk("d1", 0, "Rated flow 250 m3/h")
    search.search("rated flow", allowed_document_ids=scope)
    assert len(counted) == 2


def test_the_case_of_a_question_is_part_of_the_key(counted):
    scope = frozenset({"d1"})
    search.search("PSV set pressure", allowed_document_ids=scope)  # the abbreviation rules are case-sensitive
    search.search("psv set pressure", allowed_document_ids=scope)
    search.search("PSV  set pressure", allowed_document_ids=scope)  # spacing alone is not
    assert len(counted) == 2


def test_a_rename_ends_the_cached_result(counted):
    scope = frozenset({"d1"})
    search.search("rated flow", allowed_document_ids=scope)
    from app import document_names

    document_names.rename("d1", "A better name.pdf", None)
    search.search("rated flow", allowed_document_ids=scope)
    assert len(counted) == 2


def test_a_different_parameter_is_a_miss(counted):
    scope = frozenset({"d1"})
    search.search("rated flow", allowed_document_ids=scope)
    search.search("rated flow", limit=3, allowed_document_ids=scope)
    search.search("rated flow", rerank=False, allowed_document_ids=scope)
    search.search("rated flow", rerank_candidates=24, allowed_document_ids=scope)
    search.search("rated head", allowed_document_ids=scope)
    assert len(counted) == 5


def test_a_cached_result_is_a_copy_a_caller_cannot_spoil(counted):
    scope = frozenset({"d1"})
    search.search("rated flow", allowed_document_ids=scope)["hits"].clear()
    assert search.search("rated flow", allowed_document_ids=scope)["hits"]


def test_a_different_readable_scope_never_hits(counted):
    add_chunk("d2", 0)
    search.search("rated flow", allowed_document_ids=frozenset({"d1"}))
    search.search("rated flow", allowed_document_ids=frozenset({"d1", "d2"}))
    search.search("rated flow", allowed_document_ids=frozenset({"d2"}))
    assert len(counted) == 3
    search.search("rated flow", allowed_document_ids=frozenset({"d2", "d1"}))  # same scope, other order: a hit
    assert len(counted) == 3


def test_a_library_change_ends_the_cached_result(counted):
    scope = frozenset({"d1"})
    search.search("rated flow", allowed_document_ids=scope)
    add_chunk("d1", 1)  # a new chunk
    search.search("rated flow", allowed_document_ids=scope)
    assert len(counted) == 2
    with db.connect() as conn:  # a chunk made not retrievable
        conn.execute("UPDATE chunks SET retrievable = 0 WHERE id = 'd1-1'")
    search.search("rated flow", allowed_document_ids=scope)
    assert len(counted) == 3
    with db.connect() as conn:  # a chunk removed
        conn.execute("DELETE FROM chunks WHERE id = 'd1-0'")
    search.search("rated flow", allowed_document_ids=scope)
    assert len(counted) == 4


def test_a_result_older_than_its_lifetime_is_searched_again(counted, monkeypatch):
    scope = frozenset({"d1"})
    search.search("rated flow", allowed_document_ids=scope)
    monkeypatch.setattr(search, "SEARCH_CACHE_SECONDS", 0.0)  # off: every search runs
    search.search("rated flow", allowed_document_ids=scope)
    assert len(counted) == 2
    monkeypatch.setattr(search, "SEARCH_CACHE_SECONDS", 120.0)
    real = time.monotonic
    monkeypatch.setattr(search.time, "monotonic", lambda: real() + 500)
    search.search("rated flow", allowed_document_ids=scope)
    assert len(counted) == 3


def test_the_cache_is_bounded(counted, monkeypatch):
    monkeypatch.setattr(search, "SEARCH_CACHE_MAX", 3)
    scope = frozenset({"d1"})
    for n in range(6):
        search.search(f"question {n}", allowed_document_ids=scope)
    assert len(search._cache) == 3


# ------------------------------------------------------------------ the re-ranker's two slots


class _Enc:
    def __init__(self, n):
        self.ids = [1, 2, 3 + n]
        self.attention_mask = [1, 1, 1]
        self.type_ids = [0, 0, 1]


class _Tok:
    def encode_batch(self, pairs):
        return [_Enc(len(t)) for _, t in pairs]


class _In:
    name = "input_ids"


class _Session:
    """A stand-in model: the score depends only on the input, and it records how many runs overlap."""

    gauge = {"now": 0, "peak": 0}
    guard = threading.Lock()

    def get_inputs(self):
        return [_In()]

    def run(self, _names, feeds):
        import numpy as np

        with self.guard:
            self.gauge["now"] += 1
            self.gauge["peak"] = max(self.gauge["peak"], self.gauge["now"])
        time.sleep(0.05)
        with self.guard:
            self.gauge["now"] -= 1
        return [np.array([[float(row[2]) * 0.5] for row in feeds["input_ids"]])]


def _install(monkeypatch, slots: int):
    _Session.gauge.update(now=0, peak=0)
    idle = queue.Queue()
    for _ in range(slots):
        idle.put(_Session())
    monkeypatch.setattr(reranker, "_slots", idle)
    monkeypatch.setattr(reranker, "_session", _Session())
    monkeypatch.setattr(reranker, "_tokenizer", _Tok())


def _twenty_at_once(passages):
    out, errors = [None] * 20, []

    def one(i):
        try:
            out[i] = reranker.rerank("q", passages)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=one, args=(i,)) for i in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    return out


def test_at_most_the_slot_count_of_runs_are_in_the_model_at_once(monkeypatch):
    _install(monkeypatch, 2)
    passages = [(f"p{i}", "x" * (i + 1)) for i in range(5)]
    results = _twenty_at_once(passages)
    assert _Session.gauge["peak"] == 2
    assert all(r == results[0] for r in results)  # every search got the same scores


def test_a_search_never_waits_for_ever_for_a_slot(monkeypatch):
    _install(monkeypatch, 1)
    monkeypatch.setattr(reranker, "MAX_WAIT_SECONDS", 0.2)
    held = reranker._slots.get()  # every slot is busy
    started = time.monotonic()
    assert reranker.rerank("q", [("p0", "x")]) == []  # [] = not re-ranked: the caller keeps the fused order
    assert time.monotonic() - started < 2
    reranker._slots.put(held)
    assert len(reranker.rerank("q", [("p0", "x")])) == 1  # and the slot works again once it is free


def test_the_scores_are_the_same_with_one_slot_and_with_two(monkeypatch):
    passages = [(f"p{i}", "y" * (i + 1)) for i in range(5)]
    _install(monkeypatch, 1)
    one = reranker.rerank("q", passages)
    _install(monkeypatch, 2)
    two = reranker.rerank("q", passages)
    assert one == two and len(one) == 5


def test_slots_and_threads_follow_the_cores(monkeypatch):
    monkeypatch.setattr(settings, "rerank_threads", 0)
    for cpus, slots, threads in ((1, 1, 1), (2, 1, 2), (4, 2, 2), (12, 2, 6), (32, 2, 6)):
        monkeypatch.setattr(reranker, "_usable_cpus", lambda c=cpus: c)
        assert (reranker.slot_count(), reranker.threads_per_slot()) == (slots, threads)


def test_the_real_model_scores_the_same_with_one_slot_and_two(monkeypatch):
    if not reranker.available():
        pytest.skip("reranker model not staged")
    pairs = [(f"p{i}", ("vibration limit API 610 pump bearing " * (i + 1)).strip()) for i in range(4)]
    out = {}
    for cpus in (2, 4):  # 1 slot x 2 threads, 2 slots x 2 threads
        monkeypatch.setattr(settings, "rerank_threads", 0)
        monkeypatch.setattr(reranker, "_usable_cpus", lambda c=cpus: c)
        reranker.reset()
        out[cpus] = reranker.rerank("vibration limit for the pump", pairs)
    reranker.reset()
    assert out[2] == out[4]


# ------------------------------------------------------------------ chat comparison of twenty papers


def put_paper(doc_id: str, text: str, *, role: str | None = None, unread: bool = False) -> None:
    conn = db.connect()
    with conn:
        conn.execute(
            """INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, uploaded_at, status, chunk_count_total, page_count)
               VALUES (?, ?, ?, 1, ?, '2026-12-01T00:00:00Z', 'ready', 1, 1)""",
            (doc_id, f"{doc_id}.pdf", f"sha-{doc_id}", f"{doc_id}.pdf"))
        if role:
            conn.execute("INSERT INTO document_classification (document_id, suggested_by, document_role) VALUES (?, 'test', ?)",
                         (doc_id, role))
        shown = "" if unread else text
        conn.execute("INSERT INTO pages (document_id, page_no, text, char_count, batch_no) VALUES (?, 1, ?, ?, 0)",
                     (doc_id, shown, len(shown)))
        conn.execute(
            """INSERT INTO page_ledger (document_id, page_no, native_status, ocr_status, index_status, updated_at)
               VALUES (?, 1, ?, 'not_required', ?, '2026-12-01')""",
            (doc_id, "needs_ocr" if unread else "text", "not_retrievable" if unread else "retrievable"))
        if not unread:
            conn.execute(
                """INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)
                   VALUES (?, ?, ?, 0, 1, 1, ?, 10, ?)""", (f"{doc_id}-0", doc_id, f"{doc_id}.pdf", text, f"h-{doc_id}"))


def _model(text, calls=None):
    def generate(system, prompt):
        if calls is not None:
            calls.append(prompt)
        return '{"agree": [], "differ": []}', "test-model"
    return generate


def test_twenty_contract_parts_compare_each_papers_value_is_present_or_counted_unread(private_database):
    for n in range(20):
        put_paper(f"c{n:02d}", f"Design pressure: {10 + (n % 3)} barg\nDesign temperature: 80 °C",
                  role="CONTRACT_DOCUMENT", unread=(n == 13))
    ids = frozenset(f"c{n:02d}" for n in range(20))
    prompts = []
    result = cdc.compare("compare these contract parts", ids, allowed_document_ids=ids, generate=_model(None, prompts))
    docs = result["document_comparison"]["documents"]
    assert len(docs) == 20
    shown = {d["document_id"]: d["status"] for d in docs}
    assert shown["c13"] == "not readable"  # a paper with nothing read is counted, never taken as "does not say"
    assert sum(1 for s in shown.values() if s == "compared") == 19
    assert any("c13" in n and "could be read" in n for n in result["notices"])
    rows = {r["label"].lower(): r for r in result["document_comparison"]["values"]}
    assert len(rows["design pressure"]["cells"]) == 19 and rows["design pressure"]["status"] == "different"
    assert rows["design temperature"]["status"] == "same" and len(rows["design temperature"]["cells"]) == 19


def test_a_twenty_first_paper_is_refused_with_a_plain_sentence(private_database):
    ids = frozenset(f"c{n:02d}" for n in range(21))
    for i in ids:
        put_paper(i, "Payment term: 30 days")
    assert not cdc.asks("compare these", 21)
    sentence = cdc.over_limit_notice("compare these", 21)
    assert sentence.startswith("You picked 21 documents") and "20 or fewer" in sentence
    called = []
    result = cdc.compare("compare these", ids, allowed_document_ids=ids, generate=_model(None, called))
    assert result["answer_type"] == "insufficient_evidence"
    assert "Pick between 2 and 20 documents" in result["reason"]
    assert called == []

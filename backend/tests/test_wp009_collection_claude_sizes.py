"""Package 009: a summary of twenty picked papers through Claude fits its call limit. Invented documents only.

Measured before (2 Dec 2026): the collection summary reads four passages a call on every engine, so twenty papers of ten pages each
(400 passages) reached the 100-call limit and were refused, on Claude too (through the Claude app each call is one request).
  S1 on Claude, twenty papers of thirty pages each are summarised within the limit, and every paper is cited;
  S2 the local model keeps its own four passages a call (unchanged).
"""

import re

import pytest

from app import analysis, chat_model, db, reasoning_provider as rp, synthesis
from app.config import settings


@pytest.fixture(autouse=True)
def private_database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "sizes.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def put(doc_id: str, pages: int, chunk_text: str = "") -> None:
    conn = db.connect()
    with conn:
        conn.execute(
            """INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, uploaded_at, status, chunk_count_total, page_count)
               VALUES (?, ?, ?, 1, ?, '2026-12-01T00:00:00Z', 'ready', ?, ?)""",
            (doc_id, f"{doc_id}.pdf", doc_id, f"{doc_id}.pdf", pages * 2, pages),
        )
        n = 0
        for page in range(1, pages + 1):
            conn.execute(
                """INSERT INTO page_ledger (document_id, page_no, native_status, ocr_status, index_status, updated_at)
                   VALUES (?, ?, 'text', 'not_required', 'retrievable', '2026-12-01')""",
                (doc_id, page),
            )
            for _ in range(2):
                conn.execute(
                    """INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 10, ?)""",
                    (f"{doc_id}-{n}", doc_id, f"{doc_id}.pdf", n, page, page, f"Inspection is scheduled on page {page}. {chunk_text}".strip(),
                     f"h-{doc_id}-{n}"),
                )
                n += 1


class FakeClaude(rp.ClaudeProvider):
    def __init__(self):  # no key, no network: the writer below answers
        pass


def cite_all(system: str, prompt: str) -> synthesis.Generation:
    markers = re.findall(r"(\[S\d+\]) \(", prompt)
    return synthesis.Generation("Inspection is scheduled " + " ".join(markers) + ".", truncated=False, model="claude (test)")


def test_s1_twenty_papers_of_thirty_pages_fit_the_limit_on_claude(monkeypatch):
    ids = frozenset(f"p{n:02d}" for n in range(20))
    for d in ids:
        put(d, 30)
    calls = []
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: FakeClaude())

    def writer(system, prompt, *, target_words):
        calls.append(len(re.findall(r"\[S\d+\] \(", prompt)))
        return cite_all(system, prompt)

    monkeypatch.setattr(analysis, "collection_claude_generate", writer)
    result = analysis.collection_summary("Summarize these twenty documents in one page", ids, allowed_document_ids=ids,
                                         model="claude", explicit_document_selection=True)  # fmt: skip
    assert result["answer_type"] == "generated", result["reason"]
    assert result["provider"] == "claude"
    assert result["summary_coverage"]["cited_documents"] == 20
    assert len(calls) < synthesis.COLLECTION_MAX_CALLS
    assert max(calls) > synthesis.COLLECTION_BATCH_SIZE  # Claude reads more than four passages a call


def test_s2_the_local_model_keeps_four_passages_a_call():
    ids = frozenset({"pa", "pb"})
    for d in ids:
        put(d, 5)
    seen = []

    def writer(system, prompt):
        seen.append(len(re.findall(r"\[S\d+\] \(", prompt)))
        return cite_all(system, prompt)

    result = analysis.collection_summary("Summarize these two documents in one page", ids, allowed_document_ids=ids, generate=writer)
    assert result["answer_type"] == "generated", result["reason"]
    assert max(seen[:-1]) <= synthesis.COLLECTION_BATCH_SIZE  # every call before the final one


def test_s3_passages_of_real_size_are_not_cut_to_the_local_window_on_claude(monkeypatch):
    """Review A1 of 3ae52368: the batch was cut to the LOCAL window (num_ctx less the answer), so forty passages of about 1,000
    characters lost sources and the summary was refused. On Claude the budget is Claude's."""
    monkeypatch.setattr(settings, "num_ctx", 8192)
    filler = "The vendor shall submit the inspection and test plan with each hold point named and witnessed. " * 10  # ~1,000 chars
    ids = frozenset(f"p{n:02d}" for n in range(20))
    for d in ids:
        put(d, 30, filler)
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: FakeClaude())
    seen = []

    def writer(system, prompt, *, target_words):
        seen.append(len(re.findall(r"\[S\d+\] \(", prompt)))
        return cite_all(system, prompt)

    monkeypatch.setattr(analysis, "collection_claude_generate", writer)
    result = analysis.collection_summary("Summarize these twenty documents in one page", ids, allowed_document_ids=ids,
                                         model="claude", explicit_document_selection=True)  # fmt: skip
    assert result["answer_type"] == "generated", result["reason"]
    assert max(seen) >= analysis.CLAUDE_COLLECTION_BATCH  # a whole batch of real-size passages in one request


def test_s4_the_work_limit_on_claude_names_the_claude_app(monkeypatch):
    """Review A6: the refusal said "local work limit" on Claude."""
    ids = frozenset({"pa", "pb"})
    for d in ids:
        put(d, 5)
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: FakeClaude())
    monkeypatch.setattr(synthesis, "COLLECTION_MAX_CALLS", 1)
    monkeypatch.setattr(analysis, "collection_claude_generate", lambda system, prompt, *, target_words: cite_all(system, prompt))
    result = analysis.collection_summary("Summarize these two documents in one page", ids, allowed_document_ids=ids,
                                         model="claude", explicit_document_selection=True)  # fmt: skip
    said = " ".join(result["notices"])  # what was read is kept (MR23); the limit is said in the Claude app's terms
    assert "local work limit" not in said and "requests to the Claude app" in said

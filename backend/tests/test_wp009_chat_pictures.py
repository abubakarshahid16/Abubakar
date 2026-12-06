"""Package 009: chat reads what was read from a paper's pictures (`document_parts`), labelled as an AI's words. Invented data only.

Measured before (2 Dec 2026): a stored picture reading was invisible to chat; search_documents and read_document returned nothing of it.
  P1 search_documents hands back a matching reading, labelled "AI, to be checked", with its page;
  P2 read_document of a page carries that page's readings; a page without one carries none;
  P3 a document the caller may not read gives nothing (rule 5), nor does a reading of an older file of the document.
"""

import pytest

from app import chat_tools, db, document_parts as DP
from app.config import settings


@pytest.fixture(autouse=True)
def private_database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "pictures.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    conn = db.connect()
    with conn:
        for doc in ("da", "db"):
            conn.execute(
                """INSERT INTO documents (id, filename, sha256, size_bytes, stored_path, uploaded_at, status, chunk_count_total, page_count)
                   VALUES (?, ?, ?, 1, ?, '2026-12-01T00:00:00Z', 'ready', 2, 2)""",
                (doc, f"{doc}.pdf", f"sha-{doc}", f"{doc}.pdf"),
            )
            for page in (1, 2):
                conn.execute(
                    """INSERT INTO chunks (id, document_id, filename, ordinal, page_start, page_end, text, token_count, content_hash)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 10, ?)""",
                    (f"{doc}-{page}", doc, f"{doc}.pdf", page, page, page, f"Page {page} general notes.", f"h-{doc}-{page}"),
                )
        DP.put(conn, "da", "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=2, file_sha256="sha-da",
               text="Sketch shows agitator blade tilt of 45 degrees.")  # fmt: skip
        DP.put(conn, "db", "picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=2, file_sha256="an-older-file",
               text="Sketch shows agitator blade tilt of 30 degrees.")  # fmt: skip
    yield
    db.reset_connection()


ALL = frozenset({"da", "db"})


def test_p1_search_finds_the_reading_as_a_labelled_source():
    # 6 Dec 2026 (it was context only from 2 Dec): a picture reading is a numbered source under the AI-reading label; a quote
    # from it is checked against the reading's own text
    run = chat_tools.run_search_documents({"query": "agitator blade tilt"}, allowed_document_ids=ALL)
    readings = [s for s in run.sources_added if "45 degrees" in s["text"]]
    assert len(readings) == 1 and readings[0]["ai_reading"] is True and run.context == []
    assert readings[0]["section"] == "AI reading of the picture, to be checked"
    assert run.context_documents == ["da"]  # the reading of db's older file is never served
    assert "passage(s) read from pictures" in run.note


def test_p2_read_document_carries_the_readings_of_the_pages_read():
    def readings(run):
        return [s for s in run.sources_added if s.get("ai_reading")]

    page2 = chat_tools.run_read_document({"document_id": "da", "pages": [2]}, allowed_document_ids=ALL)
    assert any("45 degrees" in s["text"] for s in readings(page2))
    page1 = chat_tools.run_read_document({"document_id": "da", "pages": [1]}, allowed_document_ids=ALL)
    assert readings(page1) == []
    whole = chat_tools.run_read_document({"document_id": "da"}, allowed_document_ids=ALL)
    assert any("45 degrees" in s["text"] for s in readings(whole))


def test_p3_nothing_from_a_document_the_caller_may_not_read():
    run = chat_tools.run_search_documents({"query": "agitator blade tilt"}, allowed_document_ids=frozenset({"db"}))
    assert not [s for s in run.sources_added if s.get("ai_reading")] and run.context_documents == []
    assert chat_tools.picture_readings(frozenset({"db"}), document_id="da") == []

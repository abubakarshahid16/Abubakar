"""A paper of ONLY scanned pages (no text layer at all) goes through the existing recognition route.

Every PDF is invented (a rasterised sentence inserted as a picture). No real recognition runs: the engine is faked at the
boundary `ocr.py` owns. A page counts as read only if text or a picture reading came back.
"""

from __future__ import annotations

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import db, ocr, page_ledger, states
from app.config import settings
from app.db import connect

SENTENCE = "The invented widget shall be inspected every thirty days by a trained person. " * 8


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.sqlite")
    db.reset_connection()
    db.init_db()
    yield
    db.reset_connection()


def _image_only_pdf(path, pages: int = 2) -> str:
    """Pages that hold one picture and no text layer at all."""
    src = pymupdf.open()
    sheet = src.new_page()
    sheet.insert_textbox(pymupdf.Rect(72, 90, 540, 740), SENTENCE, fontsize=10)
    png = sheet.get_pixmap(dpi=100, colorspace=pymupdf.csGRAY).tobytes("png")
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        page.insert_image(page.rect, stream=png)
    doc.save(str(path))
    doc.close()
    return str(path)


def _upload(path) -> str:
    from app.main import app

    with open(path, "rb") as fh:
        return TestClient(app).post(
            "/api/documents", files={"file": ("doc.pdf", fh, "application/pdf")}
        ).json()["document"]["id"]


class _Future:
    def __init__(self, value):
        self._value = value

    def result(self, timeout=None):
        return self._value


class _InlinePool:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def submit(self, fn, *args, **kwargs):
        return _Future(fn(*args, **kwargs))

    def shutdown(self, **_kw):
        return None


def _reads(stored_path, sha256, page_nos):
    return [(p, SENTENCE, 0.95, 0.9, 12, 0, 0.5, 0, "", None) for p in page_nos]


def _fails(stored_path, sha256, page_nos):
    return ocr.failed_rows(page_nos, "engine_unavailable: RuntimeError")


def _run(doc_id, monkeypatch, batch):
    from app.ingest import IngestionWorker

    monkeypatch.setattr(ocr.cf, "ProcessPoolExecutor", _InlinePool)
    monkeypatch.setattr(ocr, "recognise_batch", batch)
    return IngestionWorker().process(doc_id)


def test_an_image_only_paper_has_its_pages_stored_and_sent_to_recognition(tmp_path):
    doc_id = _upload(_image_only_pdf(tmp_path / "scan.pdf", pages=3))
    from app import extract

    extract.extract_document(doc_id)
    rows = connect().execute(
        "SELECT page_no, needs_ocr FROM pages WHERE document_id = ? ORDER BY page_no",
        (doc_id,),
    ).fetchall()
    assert [(r["page_no"], r["needs_ocr"]) for r in rows] == [(1, 1), (2, 1), (3, 1)]
    assert ocr.pending_pages(doc_id) == [1, 2, 3]


def test_an_image_only_paper_is_read_and_searchable_after_recognition(tmp_path, monkeypatch):
    doc_id = _upload(_image_only_pdf(tmp_path / "scan.pdf"))
    _run(doc_id, monkeypatch, _reads)
    row = connect().execute(
        "SELECT status, error_message, chunk_count FROM documents WHERE id = ?", (doc_id,)
    ).fetchone()
    assert row["status"] == states.READY, row["error_message"]
    assert row["chunk_count"] > 0
    ledger = page_ledger.rows(doc_id)
    assert [r["ocr_status"] for r in ledger] == ["done", "done"]


def test_an_image_only_paper_whose_recognition_fails_is_counted_not_read_never_empty(
    tmp_path, monkeypatch
):
    doc_id = _upload(_image_only_pdf(tmp_path / "scan.pdf"))
    _run(doc_id, monkeypatch, _fails)
    row = connect().execute(
        "SELECT status, error_message FROM documents WHERE id = ?", (doc_id,)
    ).fetchone()
    assert row["status"] == states.NO_SEARCHABLE_CONTENT
    ledger = page_ledger.rows(doc_id)
    assert len(ledger) == 2
    assert all(r["ocr_status"] == "failed" for r in ledger)
    # not read is said, with the reason; no page is treated as an empty page
    assert all("engine_unavailable" in (r["ocr_reason"] or "") for r in ledger)
    from app import agent_review_text

    state = agent_review_text.read(connect(), doc_id)
    assert state.state == "no text"
    assert state.pages_not_read == [1, 2]


def test_a_recognised_image_only_paper_is_readable_for_the_review_and_its_kind_is_named(
    tmp_path, monkeypatch
):
    doc_id = _upload(_image_only_pdf(tmp_path / "scan.pdf"))
    _run(doc_id, monkeypatch, _reads)
    from app import agent_review_kind, agent_review_text

    state = agent_review_text.read(connect(), doc_id)
    assert state.state == "readable", state.sentence
    assert state.pages_not_read == []
    kind = agent_review_kind.read_kind(connect(), doc_id)
    assert kind["method"] != "no_pages"

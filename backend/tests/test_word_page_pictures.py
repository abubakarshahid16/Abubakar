"""A Word file's pages are drawn like a PDF's (owner rule, 6 Dec 2026: never an empty viewer for a .docx).

The .docx is converted to PDF once per checksum (local LibreOffice; the unit tests stand a pymupdf PDF in for it, and one test
runs the real converter when it is installed), and the quote decides the page: the stored page number is Word's own and the
converted layout may differ, so the quote is searched on the converted pages. Found elsewhere: that page. Not found, or no quote:
the stored page with a plain note, never a wrong page silently. No converter or a failure: the viewer is told why (a 404 that
names it). Invented documents only."""

from __future__ import annotations

import shutil
import time
import zipfile

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import vector_convert, word_render
from app.config import settings
from app.db import connect
from app.main import app
from tests.test_p3_review_jobs import _user, temp_storage, world  # noqa: F401 - fixtures

DOC_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
)
PAGE_BREAK = '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'


def _docx(path, pages: list[str]):
    body = PAGE_BREAK.join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in pages)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", DOC_XML.format(body=body))
    return str(path)


def _pdf_bytes(pages: list[str]) -> bytes:
    with pymupdf.open() as doc:
        for text in pages:
            doc.new_page().insert_text((72, 100), text, fontsize=11)
        return doc.tobytes()


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(settings, "word_page_pictures_enabled", True)
    word_render._FAILED.clear()


def _word_paper(world, tmp_path, pages):
    path = _docx(tmp_path / "paper.docx", pages)
    with connect() as conn:
        conn.execute("UPDATE documents SET stored_path = ?, pagination = 'flow' WHERE id = ?", (path, world["sub"]))
    return path


def _stand_in(monkeypatch, pages):
    calls = []

    def fake(source):
        calls.append(str(source))
        return _pdf_bytes(pages), ""

    monkeypatch.setattr(vector_convert, "docx_to_pdf", fake)
    return calls


def _post(world, body):
    return TestClient(app).post(f"/api/documents/{world['sub']}/evidence-page", headers=world["admin"], json=body)


PRINTED = ["Cover of the invented paper.", "Scope of the invented work.", "Noise level 95 dB(A) at one metre.", "Appendix."]


def test_the_quote_decides_the_page_when_the_layout_moved(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a", "b"])
    _stand_in(monkeypatch, PRINTED)
    r = _post(world, {"page": 1, "quote": "Noise level 95 dB(A) at one metre"})
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert r.headers["x-evidence-page"] == "3" and r.headers["x-answer-located"] == "1"
    assert "Word page 1 is page 3" in r.headers["x-word-page-note"]


def test_a_quote_on_its_own_page_needs_no_note(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    _stand_in(monkeypatch, PRINTED)
    r = _post(world, {"page": 3, "quote": "Noise level 95 dB(A) at one metre"})
    assert r.headers["x-evidence-page"] == "3" and r.headers["x-answer-located"] == "1"
    assert "x-word-page-note" not in r.headers


def test_a_quote_not_found_draws_the_stored_page_and_says_it_may_differ(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    _stand_in(monkeypatch, PRINTED)
    r = _post(world, {"page": 2, "quote": "Bearing temperature shall not exceed 82 degrees."})
    assert r.status_code == 200 and r.headers["x-evidence-page"] == "2" and r.headers["x-answer-located"] == "0"
    assert "the page as printed may differ from the Word file's page 2" in r.headers["x-word-page-note"]


def test_no_quote_draws_the_stored_page_with_the_same_note(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    _stand_in(monkeypatch, PRINTED)
    r = _post(world, {"page": 4})
    assert r.status_code == 200 and r.headers["x-evidence-page"] == "4"
    assert "may differ from the Word file's page 4" in r.headers["x-word-page-note"]


def test_a_page_beyond_the_printed_layout_is_refused_in_words(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    _stand_in(monkeypatch, PRINTED)
    r = _post(world, {"page": 9, "quote": "nothing like this is printed"})
    assert r.status_code == 404 and "out of range" in r.text and "4 pages" in r.text


def test_the_conversion_runs_once_per_file(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    calls = _stand_in(monkeypatch, PRINTED)
    for page in (1, 2, 3):
        assert _post(world, {"page": page, "quote": "Scope of the invented work."}).status_code == 200
    assert len(calls) == 1
    assert (settings.data_dir / "word_pdf").is_dir() and len(list((settings.data_dir / "word_pdf").glob("*.pdf"))) == 1


def test_no_converter_is_said_never_a_blank_viewer(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)
    r = _post(world, {"page": 1, "quote": "anything"})
    assert r.status_code == 404 and "LibreOffice is not installed" in r.text


def test_a_failed_conversion_is_said_and_not_retried_at_once(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    calls = []
    monkeypatch.setattr(vector_convert, "docx_to_pdf", lambda s: (calls.append(1), (None, vector_convert.WHY_TIMEOUT_DOC))[1])
    for _ in range(2):
        r = _post(world, {"page": 1})
        assert r.status_code == 404 and "longer than" in r.text
    assert len(calls) == 1


def test_a_document_the_caller_may_not_read_is_the_same_404(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    _stand_in(monkeypatch, PRINTED)
    r = TestClient(app).post(f"/api/documents/{world['sub']}/evidence-page", json={"page": 1})
    assert r.status_code in (401, 403, 404)
    assert word_render.folder().exists() and not list(word_render.folder().glob("*.pdf"))


def test_the_old_page_image_route_draws_the_word_page_too(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    _stand_in(monkeypatch, PRINTED)
    r = TestClient(app).get(f"/api/documents/{world['sub']}/pages/2/image", headers=world["admin"])
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert "may differ" in r.headers["x-word-page-note"]


def test_the_way_back_switch_restores_no_printed_pages(world, tmp_path, monkeypatch):
    _word_paper(world, tmp_path, ["a"])
    calls = _stand_in(monkeypatch, PRINTED)
    monkeypatch.setattr(settings, "word_page_pictures_enabled", False)
    r = _post(world, {"page": 1, "quote": "x"})
    assert r.status_code == 404 and "no printed pages" in r.text and not calls


@pytest.mark.skipif(vector_convert.converter_path() is None, reason="LibreOffice is not installed here")
def test_the_real_converter_draws_an_invented_25_page_file(world, tmp_path):
    """The real LibreOffice call, once: 25 invented pages, the 21st quoted. Prints the time for the report."""
    pages = [f"Invented page {n} of the paper. " + ("Filler text. " * 5) for n in range(1, 26)]
    pages[20] = "Noise level 95 dB(A) at one metre on invented page 21."
    _word_paper(world, tmp_path, pages)
    start = time.monotonic()
    first = _post(world, {"page": 21, "quote": "Noise level 95 dB(A) at one metre"})
    took = time.monotonic() - start
    print(f"\nreal conversion of a 25-page invented .docx and first page drawn: {took:.1f} s")
    assert first.status_code == 200, first.text
    assert first.headers["x-answer-located"] == "1" and first.headers["x-evidence-page"] == "21"
    assert took < vector_convert.TIMEOUT_S
    again = time.monotonic()
    assert _post(world, {"page": 5, "quote": "Invented page 5 of the paper"}).status_code == 200
    print(f"a second page from the cached PDF: {time.monotonic() - again:.2f} s")
    assert shutil.which("soffice") or vector_convert.converter_path()

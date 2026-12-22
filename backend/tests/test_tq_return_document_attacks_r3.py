"""Reviewer A of #2325, round 3 (invented bytes only): a PDF stream is measured UNPACKED, with a bounded decompressor, before the
reader opens it; a Word opening tag longer than the reader reads is refused; the written Word document must read as XML through a
reader that refuses a DTD. Each refusal leaves the reply letter, and each route answers in under a second."""

from __future__ import annotations

import time
import zlib

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import technical_query_return as R
from app.main import app

from .test_technical_queries import temp_storage  # noqa: F401
from .test_tq_return_document import docx, p, tbl, tc, tr
from .test_tq_return_document_routes import _seed

pytestmark = pytest.mark.usefixtures("temp_storage")
PARAS = R.reply_paragraphs({"evidence": []}, {"answer": "Plan 53B is required."})
PATHS = ["/api/technical-queries/q1/returned-document", "/api/technical-queries/q1/returned-document/file",
         "/api/technical-queries/q1/returned-document/view", "/api/technical-queries/q1/reply-email.eml"]


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def _form_with_stream(raw: bytes, filt: str | None = "/FlateDecode", packed: bytes | None = None) -> bytes:
    """A one-page invented form whose page draws a second content stream holding `raw` (packed as given)."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 120), "Company response:")
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, packed if packed is not None else raw, compress=False)
    if filt:
        doc.xref_set_key(xref, "Filter", filt)
    doc.xref_set_key(page.xref, "Contents", f"[{page.get_contents()[0]} 0 R {xref} 0 R]")
    return doc.tobytes(garbage=0)


def _timed(fn):
    start = time.perf_counter()
    try:
        fn()
        result = "written"
    except R.FormError as exc:
        result = str(exc)
    return result, time.perf_counter() - start


def test_a_small_page_that_unpacks_huge_is_refused_before_it_is_read():
    raw = b"q Q\n" * 6_000_000  # 24 MB unpacked, about 25 KB packed
    data = _form_with_stream(raw, packed=zlib.compress(raw, 9))
    assert len(data) < 200_000
    result, took = _timed(lambda: R.fill_pdf(data, PARAS, False))
    assert result == "a page of the PDF is too complex to fill safely" and took < 1


def test_all_streams_together_have_a_bound(monkeypatch):
    # a lowered limit is seen only in this process: the cheap filter is called here, as the worker calls it
    monkeypatch.setattr(R, "MAX_PDF_UNPACKED", 1000)
    raw = b"0 0 m 1 1 l S\n" * 200
    result, _took = _timed(lambda: R._fill_pdf_here(_form_with_stream(raw, packed=zlib.compress(raw)), PARAS, False))
    assert result == "a page of the PDF is too complex to fill safely"


@pytest.mark.parametrize("filt", ["/ASCIIHexDecode", "[/ASCII85Decode /FlateDecode]", "/LZWDecode"])
def test_a_packing_the_check_cannot_measure_is_refused(filt):
    result, took = _timed(lambda: R.fill_pdf(_form_with_stream(b"", filt, packed=b"00>"), PARAS, False))
    assert result == "the PDF is packed in a way the app cannot check safely" and took < 1


def test_damaged_packing_is_refused():
    result, _took = _timed(lambda: R.fill_pdf(_form_with_stream(b"", packed=b"not zlib at all"), PARAS, False))
    assert result == "the PDF is packed in a way the app cannot check safely"


def test_a_picture_of_too_many_pixels_is_refused():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 120), "Company response:")
    xref = doc.get_new_xref()
    doc.update_object(xref, "<< /Type /XObject /Subtype /Image /Width 100000 /Height 100000 /ColorSpace /DeviceGray "
                            "/BitsPerComponent 8 >>")
    doc.update_stream(xref, zlib.compress(b"\0" * 1000), compress=False)
    doc.xref_set_key(xref, "Filter", "/FlateDecode")
    result, took = _timed(lambda: R.fill_pdf(doc.tobytes(garbage=0), PARAS, False))
    assert result == "the PDF is too complex to fill safely" and took < 1


def test_an_ordinary_form_still_passes_the_checks():
    raw = b"0 0 m 1 1 l S\n" * 100
    _out, done = R.fill_pdf(_form_with_stream(raw, packed=zlib.compress(raw)), PARAS, False)
    assert done["placed"] in {"in_form", "appended"}


def test_the_bomb_through_every_route_gives_the_letter_fast(tmp_path, client, monkeypatch):
    from app import vector_convert

    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)
    raw = b"q Q\n" * 6_000_000
    _seed(tmp_path, form=_form_with_stream(raw, packed=zlib.compress(raw, 9)), filename="TQ-90012 form.pdf")
    for path in PATHS:
        start = time.perf_counter()
        got = client.get(path)
        assert got.status_code == 200 and time.perf_counter() - start < 1, path
    body = client.get(PATHS[0]).json()
    assert body["kind"] == "letter" and "too complex to fill safely" in body["sentence"]


# ------------------------------------------------------------------ Word


def test_an_opening_tag_longer_than_the_reader_reads_is_refused():
    hidden = '<w:t x="' + "y" * 5000 + '">contractor words</w:t>'
    body = tbl(tr(tc(p("Company response")), f"<w:tc><w:p><w:r>{hidden}</w:r></w:p></w:tc>"))
    result, took = _timed(lambda: R.fill_word(docx(body), PARAS, False))
    assert result == R.TOO_COMPLEX and took < 1


def test_a_written_file_that_does_not_read_as_xml_is_never_handed_out(monkeypatch):
    monkeypatch.setattr(R, "_paras_xml", lambda *a, **k: "<w:p><w:r><w:t>unclosed")
    with pytest.raises(R.FormError, match="could not be written as a valid Word file"):
        R.fill_word(docx(tbl(tr(tc(p("Company response")), tc(p())))), PARAS, False)


def test_the_well_formed_check_is_fast_on_a_large_valid_form():
    rows = "".join(tr(tc(p(f"Item {i}")), tc(p("Some contractor words here " * 5))) for i in range(8_000))  # about 64,000 elements, a large real form
    data = docx(tbl(tr(tc(p("Company response")), tc(p()))) + tbl(rows))
    result, took = _timed(lambda: R.fill_word(data, PARAS, False))
    assert result == "written" and took < 2


@pytest.fixture(autouse=True)
def _reply_email_switch_on(monkeypatch):
    from app.config import settings as _s

    monkeypatch.setattr(_s, "tq_eml_export_enabled", True)

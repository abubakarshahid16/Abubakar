"""Old vector pictures (EMF/WMF) inside a Word file: no converter is installed here, so each one is said as "picture not
readable: EMF/WMF", counted apart, never sent to a reader and never skipped in silence. Invented values only."""

from __future__ import annotations

import struct
import zipfile

import pytest

from app import access, db, fts_index, word_pages, word_pictures
from app import document_parts as DP
from app import part_reading as PR
from app.config import settings
from tests import docx_builder as d
from tests.fake_tokenizer import install_if_missing
from tests.test_word_page_markers import LONG, _drawing, _png, _rels, _stub_engine


def _emf() -> bytes:
    """An invented EMF: the header record (type 1, size 88) with the " EMF" signature at byte 40."""
    head = struct.pack("<II", 1, 88) + b"\x00" * 32 + b" EMF" + b"\x00" * 44
    return head


def _wmf() -> bytes:
    """An invented placeable WMF: the 0x9AC6CDD7 key, then a metafile header."""
    return b"\xd7\xcd\xc6\x9a" + b"\x00" * 18 + struct.pack("<HHHH", 1, 9, 0x0300, 0) + b"\x00" * 8


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    from app import vector_convert

    monkeypatch.setattr(vector_convert, "converter_path", lambda: None)  # these tests are about NO converter
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "pages.sqlite")
    monkeypatch.setattr(settings, "auth_mode", access.AUTH_DISABLED)
    monkeypatch.setattr(settings, "docx_input_enabled", True)
    monkeypatch.setattr(settings, "datasheet_office_input", False)
    monkeypatch.setattr(settings, "word_page_markers_enabled", True)
    install_if_missing(monkeypatch)
    word_pages._CACHE.clear()
    db.reset_connection()
    db.init_db()
    fts_index.ensure_schema()
    yield


def _word_with_vectors(tmp_path):
    body = (
        d.para("Layout", style="Heading1")
        + f"<w:p>{d.run('Plain ' + LONG)}{_drawing('rId1')}</w:p>"
        + f"<w:p>{_drawing('rId2')}</w:p>"
        + f"<w:p>{_drawing('rId3')}</w:p>"
    )
    path = d.build(
        tmp_path / "v.docx",
        body,
        extra={"word/_rels/document.xml.rels": _rels("media/a.png", "media/b.emf", "media/c.wmf")},
    )
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("word/media/a.png", _png())
        zf.writestr("word/media/b.emf", _emf())
        zf.writestr("word/media/c.wmf", _wmf())
    return path


def test_the_emf_and_wmf_bytes_are_known_by_their_own_header_not_only_their_name():
    assert word_pictures.is_vector(_emf())
    assert word_pictures.is_vector(_wmf())
    assert word_pictures.is_vector(b"x", "media/old.EMF")
    assert not word_pictures.is_vector(_png(), "media/a.png")
    assert not word_pictures.is_vector(None, "media/a.png")


def test_a_vector_picture_is_said_and_counted_and_the_png_is_still_read(tmp_path, monkeypatch):
    path = _word_with_vectors(tmp_path)
    asked = _stub_engine(monkeypatch, {1: "Tank label"})
    result = word_pictures.read_document(path)
    assert asked == [1]  # only the PNG reaches the engine
    assert result == {"asked": 1, "not_readable": 2, "emf_wmf_not_readable": 2}
    stored = word_pictures.stored_readings(path)
    assert stored[1].text == "Tank label"
    for no in (2, 3):
        assert stored[no].text == ""
        assert stored[no].reason == word_pictures.WHY_VECTOR
        assert stored[no].reason.startswith("picture not readable: EMF/WMF")


def test_a_vector_that_is_not_read_never_counts_as_a_picture_read(tmp_path, monkeypatch):
    path = _word_with_vectors(tmp_path)
    _stub_engine(monkeypatch, {1: "Tank label"})
    word_pictures.read_document(path)
    from app import docx_reader

    proof = docx_reader.read_structure(path).proof
    assert (proof.pictures_in_file, proof.pictures_read) == (3, 1)


def test_the_reader_lane_never_hands_a_vector_picture_over_and_stores_the_reason(tmp_path):
    path = _word_with_vectors(tmp_path)
    conn = db.connect()
    parts = [
        {"kind": "picture", "no": 1, "page": 1, "target": "word/media/a.png"},
        {"kind": "picture", "no": 2, "page": 1, "target": "word/media/b.emf"},
        {"kind": "picture", "no": 3, "page": 1, "target": "word/media/c.wmf"},
    ]
    handed: list[bytes] = []

    def ask(png: bytes, name: str):
        handed.append(name)
        return {"kind": "other", "reading": "a label", "not_understood": ""}, "model-x"

    # the image is below the smallest edge the reader takes, so use a larger invented PNG for picture 1
    import io

    from PIL import Image

    big = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(big, "PNG")
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("word/media/a.png", big.getvalue())
    counts = PR.read_pictures(conn, "doc_h1", path, parts, ask, method=DP.FILE)
    assert handed == ["picture 1"]
    assert counts.get(DP.NOT_READABLE) == 2
    rows = {(r["kind"], r["part_no"]): r for r in DP.of(conn, "doc_h1")}
    for no in (2, 3):
        assert rows[("picture", no)]["state"] == DP.NOT_READABLE
        assert rows[("picture", no)]["reason"] == word_pictures.WHY_VECTOR

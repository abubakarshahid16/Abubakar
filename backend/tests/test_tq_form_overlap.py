"""Words over words on a filled form's pages are named to the person who opens it. Invented forms only."""

from __future__ import annotations

import sqlite3

import fitz
import pytest

from app import technical_query_return as R
from app import tq_form_overlap as O

REPLY = ["Fit the invented lid as drawn.", "Send the lid list with the next issue.", "Keep the shed closed until then."]


def _pdf(*pages: list[tuple[float, float, str]], bold_twice=False) -> bytes:
    doc = fitz.open()
    for texts in pages:
        page = doc.new_page()
        for x, y, text in texts:
            page.insert_text((x, y), text, fontsize=10)
            if bold_twice:
                page.insert_text((x + 0.4, y), text, fontsize=10)
    return doc.tobytes()


def _lines(top=200.0, step=14.0):
    return [(60, top + i * step, text) for i, text in enumerate(REPLY)]


def _view(tmp_path, data: bytes, **more) -> dict:
    path = tmp_path / "form.pdf"
    path.write_bytes(data)
    return R._view({"path": str(path), **more})


def test_a_label_over_the_reply_is_named_with_its_page(tmp_path):
    shown = _view(tmp_path, _pdf(_lines(), [*_lines(), (62, 203, "Label Company"), (62, 217, "Anyone may read")]))
    assert shown["overlap"] == [2] and shown["note"] == "Words lie over other words on page 2. Check the form there before you use it."
    assert len(shown["pages"]) == 2  # nothing is held back
    assert _view(tmp_path, _pdf(_lines(), [*_lines(), (62, 203, "Label Company"), (62, 217, "Anyone may read")])) == shown  # kept with the pages


def test_a_label_that_lies_between_two_lines_is_named_too(tmp_path):
    assert _view(tmp_path, _pdf([*_lines(), (62, 207, "Label Company")]))["overlap"] == [1]


@pytest.mark.parametrize("data", [
    _pdf(_lines()),
    _pdf(_lines(step=10.0)),  # lines set tight
    _pdf(_lines(), bold_twice=True),  # bold made by printing twice
    _pdf([*_lines(), (320, 200, "Beside it, in the next column")]),
], ids=["plain", "tight lines", "bold printed twice", "two columns"])  # fmt: skip
def test_a_clean_page_is_not_named(tmp_path, data):
    shown = _view(tmp_path, data)
    assert shown["overlap"] == [] and shown["note"] is None


HEAD = [(60, 60, "Invented lid form"), (62, 62, "Issued for the shed")]


def test_what_the_contractors_own_form_prints_over_itself_is_not_laid_at_the_replys_door(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "_stored_bytes", lambda _document: _pdf(HEAD))
    assert _view(tmp_path, _pdf([*HEAD, *_lines()]), document_id="d1")["overlap"] == []
    assert _view(tmp_path, _pdf([*HEAD, *_lines()], [*HEAD, *_lines(), (62, 203, "Label Company")]), document_id="d1")["overlap"] == [2]


def test_a_page_that_moved_keeps_the_contractors_own_words_out_and_the_new_ones_in(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "_stored_bytes", lambda _document: _pdf(_lines(), HEAD))
    low = [(x, y + 5.4, text) for x, y, text in HEAD]
    assert _view(tmp_path, _pdf(_lines(), [*_lines(), (62, 203, "Label Company")], low), document_id="d1")["overlap"] == [2]


def test_slanted_text_and_words_on_a_line_are_not_named(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    at = fitz.Point(100, 500)
    page.insert_text(at, "INVENTED STAMP FOR THE LID", fontsize=30, morph=(at, fitz.Matrix(35)))
    page.insert_text((60, 200), "_" * 40)
    page.insert_text((60, 200), "Name of the lid maker")
    assert _view(tmp_path, doc.tobytes())["overlap"] == []


@pytest.mark.parametrize("why", [R.FormError(R.PDF_BUSY), OSError("gone"), sqlite3.OperationalError("database is locked")])
def test_a_failed_measure_never_takes_the_pages_away_and_the_next_look_measures_again(tmp_path, monkeypatch, why):
    data = _pdf([*_lines(), (62, 203, "Label Company")])

    def fails(_document):
        raise why

    with monkeypatch.context() as m:
        m.setattr(R, "_stored_bytes", fails)
        shown = _view(tmp_path, data, document_id="d1")
    assert len(shown["pages"]) == 1 and "overlap" not in shown and shown["note"] is None
    assert _view(tmp_path, data)["overlap"] == [1]


def test_an_own_form_that_cannot_be_read_takes_nothing_off(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "_stored_bytes", lambda _document: b"%PDF-1.7 nothing")
    assert _view(tmp_path, _pdf([*_lines(), (62, 203, "Label Company")]), document_id="d1")["overlap"] == [1]


def test_the_sentence_names_every_page_and_joins_the_other_note():
    assert O.words([]) is None
    assert O.words([2, 3, 5]).startswith("Words lie over other words on pages 2, 3 and 5.")

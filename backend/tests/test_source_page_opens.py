"""Every kind of source a query reply can cite opens its page, or says in one plain sentence why not (owner, 23 Dec 2026). Invented files
and words only. A quote never travels in an address; a document the person may not read is the same 404 as one that does not exist."""

from __future__ import annotations

import zipfile

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import db, source_page, word_render
from app.config import settings
from app.main import app
from tests.test_document_original_file import _as_user, _doc, _stored, temp_storage  # noqa: F401 - fixture

LID = "The invented lid shall be round and painted green on both of its sides."
PAGES = ["Contents of the invented book.", "Lids are kept in a dry place.", LID, "The end of the invented book."]


@pytest.fixture()
def client():
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture()
def book(tmp_path):
    path = tmp_path / "uploads" / "book.pdf"
    with pymupdf.open() as pdf:
        for text in PAGES:
            pdf.new_page().insert_text((60, 100), text, fontsize=11)
        pdf.save(str(path))
    _doc("book", "Invented book.pdf", "sha-book", path)
    with db.connect() as conn:
        for n, text in enumerate(PAGES, 1):
            conn.execute("INSERT INTO pages (document_id,page_no,text,char_count,batch_no) VALUES ('book',?,?,?,1)", (n, text, len(text)))
    return path


def _ask(client, doc, **body):
    return client.post(f"/api/documents/{doc}/evidence-page", json=body)


def _why(r):
    assert r.status_code == 404, r.text
    return r.json()["detail"]["message"]


@pytest.mark.parametrize(("stated", "note"), [
    (3, None), (1, "not page 1"), (2, "not page 2"), (40, "not page 40"), (None, "states no page")])
def test_a_reply_link_opens_the_page_its_words_stand_on(client, book, stated, note):
    r = _ask(client, "book", page=stated, quote=LID, find_quote=True)
    assert r.status_code == 200, r.text
    assert (r.headers["x-evidence-page"], r.headers["x-answer-located"]) == ("3", "1")
    assert (note in r.headers["x-word-page-note"]) if note else "x-word-page-note" not in r.headers


def test_words_that_are_not_in_the_file_never_move_the_page(client, book):
    other = "The invented lid shall be round and painted purple on both of its sides."
    r = _ask(client, "book", page=2, quote=other, find_quote=True)
    assert (r.headers["x-evidence-page"], r.headers["x-answer-located"]) == ("2", "0")
    assert _ask(client, "book", page=1, quote="invented", find_quote=True).headers["x-evidence-page"] == "1"  # too short to say which
    first = _ask(client, "book", quote=other, find_quote=True)
    assert first.headers["x-evidence-page"] == "1" and "first page" in first.headers["x-word-page-note"]
    assert "out of range (document has 4)" in _why(_ask(client, "book", page=40, quote=other, find_quote=True))


def test_other_callers_keep_the_page_they_asked_for(client, book):
    assert _ask(client, "book", page=1, quote=LID).headers["x-evidence-page"] == "1"
    assert _ask(client, "book", quote=LID).status_code == 422


@pytest.mark.parametrize(("name", "body", "why"), [
    ("sheet.csv", b"a,b\n1,2\n", source_page.NO_PAGES), ("bad.pdf", b"%PDF-1.7 broken", source_page.DAMAGED), ("gone.pdf", None, source_page.FILE_GONE)])
def test_a_file_with_no_page_to_draw_says_why(client, tmp_path, name, body, why):
    path = _stored(tmp_path, name, body or b"x")
    _doc("odd", name, f"sha-{name}", path)
    if body is None:
        path.unlink()
    assert _why(_ask(client, "odd", page=1, quote=LID, find_quote=True)) == why
    assert _why(client.get("/api/documents/odd/pages/1/image")) == why
    assert client.get("/api/documents/odd/original").status_code == (404 if body is None else 200)  # the file itself is offered


def test_a_workbook_is_not_drawn_as_a_page(client, tmp_path):
    path = tmp_path / "uploads" / "sheet.xlsx"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", "<workbook/>")
    _doc("sheet", "sheet.xlsx", "sha-x", path)
    assert _why(_ask(client, "sheet", page=1)) == source_page.NO_PAGES


def test_a_word_file_with_no_stated_page_opens_its_first_page(monkeypatch):
    drawn = {1: word_render.Drawn(doc={"id": "w"}, page=1, note="x"), None: word_render.Drawn(refusal="no page was given for this Word file")}
    monkeypatch.setattr(word_render, "draw", lambda doc, page, quote: drawn[page])
    assert source_page.word_page({}, None, "words", True).note == "The source states no page, so the first page is shown."
    assert source_page.word_page({}, None, "words", False).refusal


@pytest.mark.parametrize("name", ["Lid \u2013 sheet 4.pdf", "\u063a\u0637\u0627\u0621.pdf", 'a"b\r\nX-Bad: 1.pdf'])
def test_any_file_name_can_be_opened(client, tmp_path, name):
    _doc("named", name, "sha-n", _stored(tmp_path, "n.pdf", b"%PDF-1.7 x"))
    r = client.get("/api/documents/named/original")
    assert r.status_code == 200 and "x-bad" not in r.headers
    assert r.headers["content-type"].startswith("application/pdf")


def test_an_address_opened_by_itself_shows_a_sentence_and_the_apps_own_request_keeps_its_answer(client, book, monkeypatch):
    _as_user(monkeypatch)  # signed in, may read nothing
    tab = {"accept": "text/html,application/xhtml+xml"}
    hidden, unknown = (client.get(f"/api/documents/{d}/original", headers=tab) for d in ("book", "no-such"))
    assert hidden.status_code == unknown.status_code == 404
    assert hidden.text == unknown.text and "This file did not open" in hidden.text and "{" not in hidden.text.split("<body")[1]
    assert client.get("/api/documents/book/original").json()["detail"]["message"] == "no document with that id"
    assert _why(_ask(client, "book", page=1, quote=LID, find_quote=True)) == "no document with that id"
    assert client.get("/api/documents/book", headers=tab).headers["content-type"] == "application/json"  # not a file's address


def test_a_file_that_may_be_read_opens_in_its_own_tab_as_before(client, book):
    r = client.get("/api/documents/book/original", headers={"accept": "text/html"})
    assert r.status_code == 200 and r.content == book.read_bytes()
    assert settings.data_dir  # the temporary folder of the fixture

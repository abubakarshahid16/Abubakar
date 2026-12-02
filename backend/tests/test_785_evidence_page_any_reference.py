"""R21 side by side from every page reference (owner, 2 Dec 2026): one page of one document with a given quote boxed on it, for
a reference that is not an old-engine finding (a general review's comment, the page-by-page list, a chat source).

What must hold: the quote travels in the body, never the URL; a quote found on the page is boxed and says so; a quote not on
the page gives the page with no box and says so; with no page, a clause's page in the book is found and its sentence boxed; a
clause not in the book is a 404 that says so; a document the caller may not read is the SAME 404 as one that does not exist
(the page image's own grant check); the route writes nothing. Invented PDFs and words only.
"""

from __future__ import annotations

import pymupdf
from fastapi.testclient import TestClient

from app.db import connect
from app.main import app
from tests.test_p3_review_jobs import _user, temp_storage, world  # noqa: F401 - fixtures

RULE = "6.2 Noise. Equipment noise level shall not exceed 90 dB(A)."
PAPER = "Pump shall comply with the invented code. Noise level 95 dB(A) at one metre."


def _pdf(path, lines):
    with pymupdf.open() as doc:
        for text in lines:
            page = doc.new_page()
            page.insert_text((72, 100), text, fontsize=11)
        doc.save(str(path))
    return str(path)


def _files(world, tmp_path):
    with connect() as conn:
        conn.execute(
            "UPDATE documents SET stored_path = ?, page_count = 2 WHERE id = ?",
            (
                _pdf(tmp_path / "rule.pdf", ["Foreword of the invented book.", RULE]),
                world["std"],
            ),
        )
        conn.execute(
            "UPDATE documents SET stored_path = ? WHERE id = ?",
            (_pdf(tmp_path / "paper.pdf", [PAPER]), world["sub"]),
        )
        # the clause's heading starts a chunk on page 2 of the invented book
        conn.execute(
            "INSERT INTO chunks (id,document_id,filename,ordinal,page_start,page_end,section,kind,text,token_count,"
            "content_hash,retrievable) VALUES ('std-c2',?,'rule.pdf',1,2,2,'6.2','prose',?,1,'h-std-2',1)",
            (world["std"], RULE),
        )


def _post(doc_id, headers, body, **params):
    return TestClient(app).post(
        f"/api/documents/{doc_id}/evidence-page",
        headers=headers,
        json=body,
        params=params,
    )


def test_a_quote_found_on_the_page_is_boxed(world, tmp_path):
    _files(world, tmp_path)
    r = _post(
        world["sub"],
        world["admin"],
        {"page": 1, "quote": "Noise level 95 dB(A) at one metre"},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"
    assert r.headers["x-answer-located"] == "1"
    assert r.headers["x-evidence-box"] == "quote"
    assert r.headers["x-evidence-page"] == "1"


def test_a_quote_not_on_the_page_gives_the_page_with_no_box(world, tmp_path):
    _files(world, tmp_path)
    r = _post(
        world["sub"],
        world["admin"],
        {"page": 1, "quote": "Bearing temperature shall not exceed 82 degrees."},
    )
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert r.headers["x-answer-located"] == "0"
    assert r.headers["x-evidence-box"] == "none"
    assert r.headers["x-evidence-scanned"] == "0"


def test_no_quote_gives_the_plain_page(world, tmp_path):
    _files(world, tmp_path)
    r = _post(world["sub"], world["admin"], {"page": 1})
    assert r.status_code == 200 and r.headers["x-answer-located"] == "0"


def test_a_clause_with_no_page_opens_the_clause_page_with_its_sentence_boxed(
    world, tmp_path
):
    _files(world, tmp_path)
    r = _post(world["std"], world["admin"], {"clause": "6.2"})
    assert r.status_code == 200, r.text
    assert r.headers["x-evidence-page"] == "2"
    assert r.headers["x-answer-located"] == "1"
    assert r.headers["x-evidence-box"] in {"clause_text", "clause_heading"}


def test_a_clause_not_in_the_book_says_so(world, tmp_path):
    _files(world, tmp_path)
    r = _post(world["std"], world["admin"], {"clause": "99.9"})
    assert r.status_code == 404
    assert "clause was not found" in r.json()["detail"]["message"]
    assert (
        _post(world["std"], world["admin"], {}).status_code == 422
    )  # neither a page nor a clause


def test_a_page_out_of_range_is_a_404(world, tmp_path):
    _files(world, tmp_path)
    assert (
        _post(world["sub"], world["admin"], {"page": 9, "quote": PAPER}).status_code
        == 404
    )


def test_a_document_the_caller_may_not_read_is_the_same_404_as_an_unknown_one(
    world, tmp_path
):
    _files(world, tmp_path)
    paper_only = _user("paperonly", [world["sub"]])
    assert (
        _post(world["sub"], paper_only, {"page": 1, "quote": PAPER}).status_code == 200
    )
    hidden = _post(world["std"], paper_only, {"clause": "6.2"})
    unknown = _post("no-such-document", paper_only, {"clause": "6.2"})
    assert hidden.status_code == unknown.status_code == 404
    shape = lambda r: (r.json()["detail"]["code"], r.json()["detail"]["message"])  # noqa: E731
    assert shape(hidden) == shape(unknown)
    # never named: no file name, no title; the only id in it is the one the caller sent (an unknown id is echoed the same way)
    assert "rule.pdf" not in hidden.text and "invented book" not in hidden.text
    stranger = _user("stranger", [])
    assert _post(world["sub"], stranger, {"page": 1}).status_code == 404


def test_the_quote_is_refused_in_the_url_and_nothing_is_written(world, tmp_path):
    _files(world, tmp_path)
    before = (
        connect().execute("SELECT COUNT(*) FROM audit_events").fetchone()[0],
        connect().execute("SELECT COUNT(*) FROM documents").fetchone()[0],
    )
    assert (
        _post(world["sub"], world["admin"], {"page": 1}, quote="x").status_code == 422
    )
    assert (
        _post(world["sub"], world["admin"], {"page": 1, "other": "x"}).status_code
        == 422
    )
    assert (
        _post(world["sub"], world["admin"], {"page": 1, "quote": PAPER}).status_code
        == 200
    )
    after = (
        connect().execute("SELECT COUNT(*) FROM audit_events").fetchone()[0],
        connect().execute("SELECT COUNT(*) FROM documents").fetchone()[0],
    )
    assert after == before

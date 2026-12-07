"""W18 live defect: "Show me a P&ID drawing from the contract documents" showed pages that were not the drawing the answer cited.
Invented documents only; no model, no network.

  * a TEXT page that mentions P&IDs, a table-of-contents page and a cover page are never "the drawing";
  * the page the answer cites (with a picture reading that says it is a drawing) comes first;
  * "that drawing" points at the first cited drawing page; "the first one" keeps the order the pictures were shown.
"""

from __future__ import annotations

import pytest

from app import chat_original_pages, chat_reference, db, document_parts
from tests.test_chat import temp_storage  # noqa: F401 - the fixture
from tests.test_w18_chat_understanding import _doc

pytestmark = pytest.mark.usefixtures("temp_storage")

PROSE = ("The Contractor shall issue the P&ID drawings for approval. LIST OF DRAWINGS: the P&ID drawing set is referenced in this procedure "
         "and every P&ID diagram shall be revised before the hold point. " * 3)
ALLOWED = frozenset({"proc", "p14", "other"})


@pytest.fixture
def library(monkeypatch):
    with db.connect() as conn:
        _doc(conn, "proc", "INV-PROC-1.pdf", "CONTRACT_DOCUMENT", [PROSE, PROSE])  # full text pages that talk about drawings
        _doc(conn, "other", "INV-OTHER-2.pdf", "CONTRACT_DOCUMENT", ["TABLE OF CONTENTS drawings 1 ... 2 ... 3"], doc_class="DRAWING")
        _doc(conn, "p14", "INV-P14.pdf", "CONTRACT_DOCUMENT",
             ["COVER", "DRAWING SHEET 2", "title block only", PROSE], doc_class="DRAWING")
        document_parts.put(conn, "p14", "page_picture", 3, method=document_parts.CLAUDE_MCP, state=document_parts.READ, page_no=3,
                           text="A P&ID drawing of the cooling water system: pumps, a tank and valves.")
        document_parts.put(conn, "p14", "page_picture", 4, method=document_parts.CLAUDE_MCP, state=document_parts.READ, page_no=4,
                           text="A table of requirements and test pressures.")

    def search(query, *, limit=10, allowed_document_ids=frozenset(), **_k):  # the library's own hits: the wrong pages first
        hits = [("proc", 1), ("other", 1), ("p14", 1), ("p14", 2), ("p14", 3), ("p14", 4)]
        return {"hits": [{"document_id": d, "page_start": p} for d, p in hits if d in allowed_document_ids]}

    monkeypatch.setattr("app.search.search", search)


def pages_for(question="Show me a P&ID drawing from the contract documents", cited=()):
    with db.connect() as conn:
        return chat_original_pages.find(conn, question, allowed=ALLOWED, passages=[{"document_id": d, "page_start": p} for d, p in cited],
                                        wants_contract=True)


def test_a_text_page_that_mentions_drawings_is_never_picked(library):
    shown = {(p["document_id"], p["page"]) for p in pages_for()}
    assert ("proc", 1) not in shown and ("proc", 2) not in shown  # full text pages that talk about P&IDs
    assert ("other", 1) not in shown  # a table of contents, even of a drawing-classed document
    assert ("p14", 1) not in shown and ("p14", 4) not in shown  # a cover page; a page whose reading is not a drawing
    assert ("p14", 3) in shown


def test_the_cited_picture_page_comes_first_before_search_hits(library):
    shown = pages_for(cited=[("p14", 3)])
    assert shown[0]["document_id"] == "p14" and shown[0]["page"] == 3
    assert "picture reading" in shown[0]["why"]
    shown = pages_for()  # without a citation the picture reading still ranks above a bare low-text page
    assert shown[0]["page"] == 3


def test_a_low_text_page_of_a_drawing_document_counts_but_a_prose_page_does_not(library):
    with db.connect() as conn:
        assert chat_original_pages.is_drawing_page(conn, "p14", 3)  # picture reading says drawing
        assert chat_original_pages.is_drawing_page(conn, "p14", 2)  # low-text page of a drawing document
        assert not chat_original_pages.is_drawing_page(conn, "p14", 4)  # prose, and its reading is not a drawing
        assert not chat_original_pages.is_drawing_page(conn, "proc", 1)


def previous_answer():
    # the earlier answer cited p14 page 3; the pictures it showed were in another order
    return {"sources": [{"document_id": "p14", "page": 3, "display_name": "INV-P14.pdf"}],
            "page_pictures": [{"document_id": "proc", "page": 1, "name": "INV-PROC-1.pdf"}, {"document_id": "other", "page": 1, "name": "INV-OTHER-2.pdf"},
                              {"document_id": "p14", "page": 2, "name": "INV-P14.pdf"}]}


def test_that_drawing_points_at_the_first_cited_drawing_page(library):
    with db.connect() as conn:
        def is_drawing(item):
            return chat_original_pages.is_drawing_page(conn, item["document_id"], int(item["page"]))

        got = chat_reference.resolve("that drawing", previous_answer(), allowed=ALLOWED, is_drawing=is_drawing)
    assert got["item"]["document_id"] == "p14" and got["item"]["page"] == 3 and "cited" in got["assumption"]


def test_an_ordinal_keeps_the_order_the_pictures_were_shown(library):
    got = chat_reference.resolve("show me the second one", previous_answer(), allowed=ALLOWED, is_drawing=lambda _i: True)
    assert got["item"]["document_id"] == "other" and "item 2" in got["assumption"]
    got = chat_reference.resolve("the first one", previous_answer(), allowed=ALLOWED, is_drawing=lambda _i: True)
    assert got["item"]["document_id"] == "proc"


def test_that_drawing_without_a_cited_drawing_falls_back_to_the_shown_order(library):
    prev = {**previous_answer(), "sources": [{"document_id": "proc", "page": 1, "display_name": "INV-PROC-1.pdf"}]}  # cited a text page
    with db.connect() as conn:
        got = chat_reference.resolve("that drawing", prev, allowed=ALLOWED,
                                     is_drawing=lambda i: chat_original_pages.is_drawing_page(conn, i["document_id"], int(i["page"])))
    assert got["item"]["document_id"] == "proc"  # nothing cited is a drawing: the old rule (first shown) still answers, with its notice

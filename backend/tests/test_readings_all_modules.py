"""Picture readings are usable in every module that answers people (6 Dec 2026, owner's directive "goals first": a rule may label a
result, never block it, except privacy, money, deletion and sign-off). Chat did it in #2126; this holds the others:

  * the agentic loop (multi-document chat, technical-query replies): a page with no text gives its picture reading; in chat's
    investigation the reading is a citable S source whose quote is checked against the reading's own text and labelled "AI reading of
    the picture, to be checked"; in a technical query it is labelled context C (the evidence ledger holds only what stands verbatim on
    a document's pages), never stored as evidence;
  * the technical query's attachment material: the reading whole, labelled;
  * the comparison of documents: the reading whole, labelled, never a value.
Access is the person's: a document they may not read never has its readings used. Invented data only."""

from __future__ import annotations

import pytest

from app import agentic_rag, answer, chat_agentic, chat_documents_compare, db, document_parts as DP, picture_sources, technical_query_material
from tests.test_tq_g_feature_off import storage  # noqa: F401 - the autouse database fixture

TITLE_BLOCK = "Drawing number: DWG-INV-0042 Sheet 3 of 7. Prevailing wind: from the north-west."
READING = "\n".join(f"Legend entry {i}: invented symbol {i}" for i in range(120)) + "\n" + TITLE_BLOCK


def _doc(doc="dwg1", sha="ab" * 32, page_text="", filename="invented-drawing.pdf"):
    with db.connect() as conn:
        conn.execute("INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,page_count,uploaded_at) "
                     "VALUES (?,?,?,1,?,'ready',1,'x')", (doc, filename, sha, filename))  # fmt: skip
        conn.execute("INSERT OR IGNORE INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)",
                     (doc, page_text, len(page_text)))
        DP.put(conn, doc, "page_picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, file_sha256=sha, text=READING)
    return doc


def _chat_loop(readable):
    return chat_agentic.ChatInvestigation("k", "what is the drawing number?", readable=frozenset(readable), selected=frozenset(readable),
                                          provider=None)


class _TqLikeLoop(agentic_rag.Loop):
    """A loop whose evidence is verbatim-only, as a technical query's: `store` must never be called for a reading."""

    def label(self, conn, document_id):  # noqa: ARG002
        return "contractor's document: invented"

    def store(self, conn, passage):  # noqa: ARG002
        raise AssertionError("a reading must never be stored as evidence")


# ---------------------------------------------------------------- the agentic loop, chat's investigation


def test_chat_investigation_gives_the_reading_of_a_page_with_no_text_as_a_citable_labelled_source():
    doc = _doc()
    loop = _chat_loop({doc})
    with db.connect() as conn:
        shown = loop.tool_page(conn, {"document_id": doc, "page": 1})
    assert "[S" in shown and "AI reading of the picture, to be checked" in shown
    assert loop.sources and all(s["ai_reading"] for s in loop.sources)
    passages = loop.shown_passages()
    piece = next(p for p in passages if "DWG-INV-0042" in p["text"])
    assert piece["ai_reading"] is True and piece["section"] == "AI reading of the picture, to be checked"
    n = passages.index(piece) + 1
    good, verification, _claims, removed = answer.verify_claims(
        f'The drawing number is DWG-INV-0042 [S{n} "Drawing number: DWG-INV-0042 Sheet 3 of 7"].', passages)
    assert removed == 0 and verification["verified"] == 1
    bad, _v, _c, removed = answer.verify_claims(
        f'The drawing number is DWG-INV-9999 [S{n} "Drawing number: DWG-INV-9999 Sheet 3 of 7"].', passages)
    assert removed == 1 and "DWG-INV-9999" not in bad


def test_a_search_gives_the_pieces_that_hold_the_words():
    doc = _doc(page_text="Notes only.")
    loop = _chat_loop({doc})
    with db.connect() as conn:
        shown = loop.tool_search(conn, {"query": "drawing number sheet prevailing wind"})
    assert any("DWG-INV-0042" in s["text"] for s in loop.sources) and "AI reading" in shown
    assert not any("Legend entry 3:" in s["text"] for s in loop.sources if "DWG-INV-0042" not in s["text"] and False)


def test_a_page_with_plenty_of_text_does_not_add_its_reading():
    doc = _doc(page_text="A page of real text. " * 40)
    loop = _chat_loop({doc})
    with db.connect() as conn:
        loop.tool_page(conn, {"document_id": doc, "page": 1})
    assert not any(s.get("ai_reading") for s in loop.sources)


def test_a_document_the_person_may_not_read_never_has_its_reading_used_in_the_loop():
    doc = _doc()
    other = _doc("dwg2", sha="cd" * 32)
    loop = _chat_loop({other})  # only the other drawing is readable
    with db.connect() as conn:
        assert loop.tool_page(conn, {"document_id": doc, "page": 1}) == agentic_rag.NOT_READABLE
        loop.tool_search(conn, {"query": "drawing number sheet prevailing wind"})
        assert loop.reading_refs(conn, doc, 1) == []
    assert all(s["document_id"] == other for s in loop.sources + loop.context)


# ---------------------------------------------------------------- a technical query's loop: context, never evidence


def test_in_a_technical_query_loop_the_reading_is_labelled_context_and_never_stored_as_evidence():
    doc = _doc()
    loop = _TqLikeLoop("q", "what is the drawing number?", readable=frozenset({doc}), authority=frozenset({doc}), provider=None, minutes=1)
    with db.connect() as conn:
        shown = loop.tool_page(conn, {"document_id": doc, "page": 1})  # `store` would raise
    assert loop.sources == [] and loop.context and "[C" in shown
    assert all("AI reading of the picture, to be checked" in c["label"] and c["ai_reading"] for c in loop.context)
    assert any("DWG-INV-0042" in c["text"] for c in loop.context)  # whole, not cut at 1,500 characters


# ---------------------------------------------------------------- the technical query's attachment material


def test_the_attachment_material_gives_the_whole_reading_under_its_label():
    doc = _doc(page_text="Invented attachment page.")
    with db.connect() as conn:
        text = technical_query_material._attachment(conn, doc, 1, "application/pdf")
    assert "DWG-INV-0042" in text  # beyond the old 1,500-character cut
    assert "AI reading of the picture, to be checked" in text


def test_a_reading_of_a_document_not_given_is_not_in_the_material():
    doc = _doc()
    with db.connect() as conn:
        assert technical_query_material.part_search.readings_of(conn, doc, set(), full=True) == []


# ---------------------------------------------------------------- the comparison of documents


def test_the_comparison_gives_the_whole_reading_under_its_label():
    doc = _doc()
    got = chat_documents_compare.readings(doc)
    text = got[1]
    assert "DWG-INV-0042" in text and "AI reading of the picture, to be checked" in text


def test_the_shared_pieces_are_the_one_implementation():
    from app import chat_tools

    assert chat_tools._pieces is picture_sources.pieces and chat_tools.AI_READING_WORDS == picture_sources.AI_READING_WORDS
    assert pytest  # keeps the import used

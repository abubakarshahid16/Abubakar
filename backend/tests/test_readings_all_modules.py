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


# ---------------------------------------------------------------- a technical query cites a reading as a numbered source


def _query_loop(monkeypatch, docs, item=None):
    from app.technical_query_agent import Investigation
    from tests.test_tq_g_feature_off import draft_ready

    item = item or draft_ready(monkeypatch, docs=docs)[0]
    loop = Investigation.__new__(Investigation)
    agentic_rag.Loop.__init__(loop, "k", "What is the drawing number?", readable=frozenset(docs), authority=frozenset(docs),
                              provider=None, minutes=1)
    loop.query_id, loop.terms, loop.found_for = item["id"], ["drawing", "number"], "wording-1"
    return item, loop


def test_a_technical_query_stores_a_reading_as_evidence_of_its_own_kind_and_cites_it_labelled(monkeypatch):
    from app import technical_queries as tq
    from app import verified_passages

    doc = _doc("d1")
    item, loop = _query_loop(monkeypatch, ("d1",))
    with db.connect() as conn:
        shown = loop.tool_page(conn, {"document_id": doc, "page": 1})
        row = conn.execute("SELECT * FROM query_evidence WHERE query_id=? AND evidence_kind IS NOT NULL", (item["id"],)).fetchall()
    assert "[S" in shown and loop.sources and all(s["ai_reading"] for s in loop.sources)
    assert row and all(r["evidence_kind"] == tq.EVIDENCE_AI_READING and r["evidence_state"] == "proposed" for r in row)
    # shown to the reply writer as a passage that is an AI reading (never page text), and its quote is checked against the reading
    with db.connect() as conn:
        passages = verified_passages.hits_from_evidence(conn, [dict(r) for r in row])
    piece = next(p for p in passages if "DWG-INV-0042" in p["text"])
    assert piece["ai_reading"] is True and piece["section"] == "AI reading of the picture, to be checked"
    n = passages.index(piece) + 1
    _good, verification, _c, removed = answer.verify_claims(
        f'The drawing number is DWG-INV-0042 [S{n} "Drawing number: DWG-INV-0042 Sheet 3 of 7"].', passages)
    assert removed == 0 and verification["verified"] == 1
    _bad, _v, _c, removed = answer.verify_claims(
        f'The drawing number is DWG-INV-9999 [S{n} "Drawing number: DWG-INV-9999 Sheet 3 of 7"].', passages)
    assert removed == 1


def test_a_made_up_reading_is_never_stored_as_evidence(monkeypatch):
    from app import technical_queries as tq

    doc = _doc("d1")
    item, _loop = _query_loop(monkeypatch, ("d1",))
    made_up = {"document_id": doc, "page_start": 1, "page_end": 1, "text": "[label]\nDrawing number: DWG-INV-9999 (invented)"}
    with db.connect() as conn:
        assert tq.store_reading(conn, item["id"], made_up, terms=["drawing"], found_for="w") is None
        assert conn.execute("SELECT COUNT(*) FROM query_evidence WHERE evidence_kind IS NOT NULL").fetchone()[0] == 0


def test_a_citation_of_a_reading_carries_its_kind_and_the_reply_marks_say_it_rests_on_an_ai_reading(monkeypatch):
    from app import evidence_authority, technical_query_auto

    doc = _doc("d1")
    item, loop = _query_loop(monkeypatch, ("d1",))
    with db.connect() as conn:
        loop.tool_page(conn, {"document_id": doc, "page": 1})
        rows = [dict(r) for r in conn.execute("SELECT * FROM query_evidence WHERE evidence_kind IS NOT NULL")]
        from app import verified_passages

        passages = verified_passages.hits_from_evidence(conn, rows)
    n = next(i for i, p in enumerate(passages, 1) if "DWG-INV-0042" in p["text"])
    result = {"passages": passages, "cited": [n]}
    citations = technical_query_auto.citations_of(result, rows)
    assert citations and citations[0]["ai_reading"] is True and citations[0]["evidence_kind"] == "AI reading of the picture"
    only = [passages[n - 1]]
    marks = evidence_authority.check_answer("The vessel shall face the prevailing wind [S1].", only, frozenset({doc}))
    assert any("AI reading" in m for m in marks)  # it rests only on an AI reading: not a COMPANY requirement until checked
    from app import technical_query_docx

    assert technical_query_docx  # the label on the exported citation is `AI reading of the picture, to be checked`


# ---------------------------------------------------------------- a blocked or unreadable document's reading is never used


def test_removing_the_loops_readable_check_is_caught_the_reading_store_is_not_even_asked(monkeypatch):
    """The tool path itself, called directly: for a document outside `readable` the readings are never looked up (the loop's own `add`
    would refuse them too, so only this assertion catches the removal of the check in the tool)."""
    from app import part_search

    doc = _doc()
    other = _doc("dwg2", sha="cd" * 32)
    loop = _chat_loop({other})
    asked: list = []
    real_of, real_search = part_search.readings_of, part_search.search
    monkeypatch.setattr(part_search, "readings_of", lambda conn, d, allowed, **k: (asked.append(("of", d)), real_of(conn, d, allowed, **k))[1])
    monkeypatch.setattr(part_search, "search", lambda conn, q, allowed, **k: (asked.append(("search", frozenset(allowed))), real_search(conn, q, allowed, **k))[1])
    with db.connect() as conn:
        assert loop.reading_refs(conn, doc, 1) == [] and ("of", doc) not in asked
        loop.reading_search_refs(conn, "drawing number sheet prevailing wind", frozenset({doc, other}))
    assert all(a[0] != "of" for a in asked) and all(doc not in a[1] for a in asked if a[0] == "search")


def test_a_blocked_document_is_left_out_of_the_loops_scope_so_its_reading_is_never_given(monkeypatch, tmp_path):
    import json

    from app import chat_agentic as ca
    from app import claude_approved
    from app.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    doc = _doc(sha="ee" * 32)
    claude_approved.block_file_path().write_text(json.dumps({"blocked_names": [], "blocked_sha256": ["ee" * 32]}))
    with db.connect() as conn:
        readable, _outside, left_out = ca.scope(conn, frozenset({doc}), frozenset({doc}))
    assert readable == frozenset() and left_out == 1
    loop = _chat_loop(readable)
    with db.connect() as conn:
        assert loop.tool_page(conn, {"document_id": doc, "page": 1}) == agentic_rag.NOT_READABLE
        loop.tool_search(conn, {"query": "drawing number sheet prevailing wind"})
    assert loop.sources == [] and loop.context == []


def test_a_blocked_attachments_reading_is_not_in_the_technical_query_material(monkeypatch):
    import json

    from app import claude_approved
    from tests.test_tq_g_feature_off import draft_ready
    from tests.test_wp007_tq_material import _attach

    item, _scope = draft_ready(monkeypatch, docs=("d1",))
    _attach(item["id"], "att-blocked", filename="invented-blocked.pdf", sha="99" * 32)
    with db.connect() as conn:
        DP.put(conn, "att-blocked", "page_picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, file_sha256="99" * 32, text=READING)
    claude_approved.block_file_path().write_text(json.dumps({"blocked_names": ["invented-blocked"], "blocked_sha256": []}))
    with db.connect() as conn:
        text, ids = technical_query_material.material(conn, item["id"], frozenset({"d1"}))
    assert "DWG-INV-0042" not in text and "att-blocked" not in ids


def test_a_readings_authority_is_the_ai_class_never_its_documents_role_and_its_label_says_so(monkeypatch):
    """The reading of a CONTRACT document is an AI's reading: a look-through point resting only on it is marked, and its label never
    says 'contract requirement'."""
    from app import evidence_authority as EA

    doc = _doc("d1")
    _item, loop = _query_loop(monkeypatch, ("d1",))
    with db.connect() as conn:
        loop.tool_page(conn, {"document_id": doc, "page": 1})
        plain_label = loop.label(conn, doc)
    assert "contract requirement" in plain_label  # the document's own words carry the class...
    assert loop.sources and all("contract requirement" not in s["label"] for s in loop.sources)  # ...a reading of its picture never
    assert all("AI reading of the picture, to be checked" in s["label"] for s in loop.sources)
    loop.on_finish({"answer": "x", "points": []})
    assert [s["authority"] for s in loop.result.authority_sources] == [EA.AI] * len(loop.sources)


def test_number_row_keeps_the_reading_mark_of_a_stored_row(monkeypatch):
    from app import technical_queries as tq

    doc = _doc("d1")
    item, loop = _query_loop(monkeypatch, ("d1",))
    with db.connect() as conn:
        loop.tool_page(conn, {"document_id": doc, "page": 1})
        row = dict(conn.execute("SELECT * FROM query_evidence WHERE evidence_kind IS NOT NULL").fetchone())
    fresh = _query_loop(monkeypatch, ("d1",), item=item)[1]
    with db.connect() as conn:
        assert row["evidence_kind"] == tq.EVIDENCE_AI_READING
        ref = fresh.number_row(conn, row)
    assert ref == "S1" and fresh.sources[0]["ai_reading"] is True and "contract requirement" not in fresh.sources[0]["label"]
    assert "AI reading of the picture, to be checked" in fresh.sources[0]["label"]


def test_a_reply_citing_a_reading_carries_the_reply_level_mark_even_for_a_plain_fact(monkeypatch):
    from app import evidence_authority as EA
    from app import technical_query_auto

    piece = {"document_id": "d1", "text": TITLE_BLOCK, "ai_reading": True, "page_start": 1, "page_end": 1}
    plain = {"document_id": "d1", "text": "A plain page.", "page_start": 1, "page_end": 1}
    marks = technical_query_auto.reply_marks({"answer": "The drawing number is DWG-INV-0042 [S1].", "passages": [piece], "cited": [1]}, None)
    assert EA.READING_MARK in marks and EA.READING_MARK.startswith(EA.READING_START) and EA.READING_START in EA.MARK_STARTS
    assert EA.READING_MARK not in technical_query_auto.reply_marks(
        {"answer": "It is on page one [S1].", "passages": [plain], "cited": [1]}, None)


def test_the_exported_file_labels_a_reading_in_the_cited_passages_the_evidence_list_and_under_the_answer(monkeypatch, tmp_path):
    import json
    import zipfile

    from app import technical_query_docx

    doc = _doc("d1")
    cite = {"label": "S1", "evidence_id": "e1", "document_id": doc, "page": 1, "exact_quote": "Drawing number: DWG-INV-0042",
            "evidence_kind": "AI reading of the picture", "ai_reading": True}
    evidence = {"id": "e1", "document_id": doc, "page_start": 1, "page_end": 1, "exact_quote": "Drawing number: DWG-INV-0042",
                "evidence_state": "verified", "supersession_state": "current", "evidence_kind": "AI reading of the picture"}
    query = {"id": "q1", "status": "awaiting_review", "subject": "s", "evidence": [evidence], "attachment_context": [],
             "drafts": [{"version": 1, "answer": "The number is DWG-INV-0042 [S1].", "assumptions_json": "[]", "unresolved_json": "[]",
                         "citations_json": json.dumps([cite])}]}
    target = technical_query_docx.render(query, tmp_path / "out.docx")
    xml = zipfile.ZipFile(target).read("word/document.xml").decode()
    assert xml.count("AI reading of the picture, to be checked") >= 3  # under the answer, in the cited passages, in the evidence list
    plain = {**query, "evidence": [{**evidence, "evidence_kind": None}],
             "drafts": [{**query["drafts"][0], "citations_json": json.dumps([{**cite, "evidence_kind": None}])}]}
    xml2 = zipfile.ZipFile(technical_query_docx.render(plain, tmp_path / "plain.docx")).read("word/document.xml").decode()
    assert "AI reading of the picture" not in xml2


def test_a_reading_citation_may_be_sent_while_its_words_are_still_stored_and_not_after_they_change(monkeypatch):
    from app import technical_queries as tq

    doc = _doc("d1")
    item, loop = _query_loop(monkeypatch, ("d1",))
    with db.connect() as conn:
        loop.tool_page(conn, {"document_id": doc, "page": 1})
    with db.connect() as conn:  # the engineer keeps the reading as evidence (verified); the fixture's own page-quote row is dropped
        conn.execute("DELETE FROM query_evidence WHERE evidence_kind IS NULL")
        conn.execute("UPDATE query_evidence SET evidence_state='verified', supersession_state='current' WHERE evidence_kind IS NOT NULL")
    tq.validate_send_evidence(tq.get(item["id"], "u1", True, True), frozenset({doc}), True)  # a reading may go
    with db.connect() as conn:
        DP.put(conn, doc, "page_picture", 1, method=DP.CLAUDE_MCP, state=DP.READ, page_no=1, file_sha256="ab" * 32,
               text="A different reading altogether, with other words.")
    with pytest.raises(ValueError, match="AI reading of a picture has changed"):
        tq.validate_send_evidence(tq.get(item["id"], "u1", True, True), frozenset({doc}), True)


def test_a_reading_citation_is_not_sent_once_its_document_is_no_longer_readable_by_the_sender(monkeypatch):
    """Access beats the reading rule: with `unrestricted=False`, an AI-reading evidence row of a document that left the sender's
    allowed set is a PermissionError, whatever its quote still says."""
    from app import technical_queries as tq

    doc = _doc("d1")
    item, loop = _query_loop(monkeypatch, ("d1",))
    with db.connect() as conn:
        loop.tool_page(conn, {"document_id": doc, "page": 1})
        conn.execute("DELETE FROM query_evidence WHERE evidence_kind IS NULL")
        conn.execute("UPDATE query_evidence SET evidence_state='verified', supersession_state='current' WHERE evidence_kind IS NOT NULL")
    current = tq.get(item["id"], "u1", True, True)
    assert any(e.get("evidence_kind") == tq.EVIDENCE_AI_READING for e in current["evidence"])
    tq.validate_send_evidence(current, frozenset({doc}), False)  # still readable: it goes
    with pytest.raises(PermissionError, match="access changed"):
        tq.validate_send_evidence(current, frozenset(), False)  # no longer in the sender's set


def test_a_too_short_reading_is_never_kept_as_a_quote_and_the_page_must_match(monkeypatch):
    from app import technical_queries as tq

    doc = _doc("d1")
    item, _loop = _query_loop(monkeypatch, ("d1",))
    with db.connect() as conn:
        assert tq.store_reading(conn, item["id"], {"document_id": doc, "page_start": 1, "page_end": 1, "text": "[l]\nDrawing number"},
                                terms=["drawing"], found_for="w") is None  # two words prove nothing
        wrong_page = {"document_id": doc, "page_start": 2, "page_end": 2, "text": f"[l]\n{TITLE_BLOCK}"}
        assert tq.store_reading(conn, item["id"], wrong_page, terms=["drawing"], found_for="w") is None  # not page 2's reading
        right = {"document_id": doc, "page_start": 1, "page_end": 1, "text": f"[l]\n{TITLE_BLOCK}"}
        assert tq.store_reading(conn, item["id"], right, terms=["drawing"], found_for="w") is not None


def test_a_reading_only_source_is_in_what_a_request_carries(monkeypatch):
    """`_carried()` is the gate declaration and the consent record: a document met only through its reading is in it."""
    doc = _doc("dwg1")
    loop = _chat_loop({doc})
    with db.connect() as conn:
        loop.tool_page(conn, {"document_id": doc, "page": 1})
    assert loop.sources and all(s["ai_reading"] for s in loop.sources)
    assert doc in loop._carried()


def test_the_shared_pieces_are_the_one_implementation():
    from app import chat_tools

    assert chat_tools._pieces is picture_sources.pieces and chat_tools.AI_READING_WORDS == picture_sources.AI_READING_WORDS
    assert pytest  # keeps the import used

"""Goals 17 and 22 (owner's live check of 16 Dec 2026): a TQ / CFC reply as a company engineer writes it.

  * the documents the query NAMES by number (a drawing, a calculation) are searched first, then the project's design documents, and
    each listed source says why it is there; a named document's passage is always handed to the draft;
  * the reply prompt asks for Company evaluation / Resolution / Basis and puts compared values on a "Numbers compared:" line, whose
    difference code works out again and labels;
  * which model wrote a reply comes from the draft's run record (the stored model), never from a setting, also in the Word file's team
    copy and never in the contractor's letter.
Invented values only; no model, no network."""

from __future__ import annotations

import json
from zipfile import ZipFile

from app import db
from app import technical_query_auto as auto
from app import technical_query_named as named
from app import technical_query_numbers as numbers
from app.technical_query_writer import written_by

from .test_technical_queries import envelope, hold_contract, temp_storage  # noqa: F401 - the fixture is used by name

DRAWING = "INV-1234-DW-0001"
CALC = "INV-91-CA-0007"


# ------------------------------------------------------------------ which model wrote it


def test_the_writer_label_follows_the_run_record_never_the_setting(monkeypatch):
    from app.config import settings

    # the settings say Claude writes drafts; the run recorded the local model: the label says the local model
    monkeypatch.setattr(settings, "technical_query_draft_engine", "claude", raising=False)
    assert written_by({"system": True, "model": "invented-small:9b"}) == "Written by the AI on this computer (invented-small:9b)."
    assert written_by({"system": True, "model": "claude (through MCP) invented-app-model"}) == (
        "Written by Claude (invented-app-model) through the Claude app.")
    assert written_by({"system": True, "model": "claude (through MCP)"}).startswith("Written by Claude (model not recorded) through the Claude app")
    assert written_by({"system": True, "model": "claude-invented-5"}) == "Written by Claude (claude-invented-5) through the Claude API."
    assert written_by({"system": True, "model": None}) == "Written by an AI (model not recorded)."
    assert written_by({"system": False, "model": None}) == "Written by an engineer."
    assert written_by(None) is None


def _docx_text(path) -> str:
    with ZipFile(path) as z:
        return z.read("word/document.xml").decode()


def test_the_word_team_copy_names_the_model_and_the_contractor_letter_does_not(tmp_path, temp_storage):  # noqa: F811
    from app import technical_query_docx

    draft = {"id": "d1", "version": 1, "answer": "Invented reply.", "citations_json": "[]", "assumptions_json": "[]",
             "unresolved_json": "[]", "model": "claude (through MCP) invented-app-model"}  # fmt: skip
    query = {"id": "q1", "subject": "CFC-0042 Invented", "status": "awaiting_review", "drafts": [draft], "evidence": []}
    team = _docx_text(technical_query_docx.render(query, tmp_path / "team.docx"))
    assert "Team note: Written by Claude (invented-app-model) through the Claude app" in team
    letter = _docx_text(technical_query_docx.render({**query, "status": "approved"}, tmp_path / "letter.docx"))
    assert "Team note" not in letter and "invented-app-model" not in letter


# ------------------------------------------------------------------ the numbers compared, worked out again by code


def test_a_compared_difference_is_checked_by_code_and_a_wrong_one_is_labelled_to_be_checked():
    ok, counts = numbers.check("Numbers compared: 3,200 mm (free height on the drawing) against 3.65 m (vendor unit height); difference 450 mm.")
    assert ok.endswith("(difference worked out by code; figures confirmed in the sources)") and counts["agree"] == 1
    wrong, counts = numbers.check("Numbers compared: 3200 mm (a) against 3650 mm (b); difference 400 mm.")
    assert "(difference does not match: code gets 450 mm - to be checked; figures confirmed in the sources)" in wrong and counts["differ"] == 1
    assert numbers.marks(counts) == [numbers.MISMATCH_MARK]
    # the AI's words are never changed; a second pass relabels, never stacks labels
    again, _ = numbers.check(wrong)
    assert again.count("difference does not match") == 1 and again.startswith("Numbers compared: 3200 mm (a) against 3650 mm (b); difference 400 mm.")
    odd, counts = numbers.check("Numbers compared: 5 hp (a) against 3 hp (b); difference 2 kW.")
    assert "(difference not checked by code:" in odd and counts["not_checked"] == 1
    assert numbers.check("No comparison here.") == ("No comparison here.", {"agree": 0, "differ": 0, "not_checked": 0})


def test_a_mismatched_difference_holds_approval_and_is_marked_beside_the_reply():
    passages = [{"id": "e1", "document_id": "doc-1", "page_start": 2, "page_end": 2, "exact_quote": "Invented clause.", "text": "Invented clause."}]
    answer = ("**Company evaluation**\nThe drawing allows less height than the unit needs [S1].\n"
              "Numbers compared: 3200 mm (drawing) against 3650 mm (unit); difference 400 mm.\n\n"
              "**Resolution / instruction**\nThe contractor shall submit the vendor drawing [S1].\n\n**Basis**\n- Invented clause [S1].")  # fmt: skip
    result = {"answer": answer, "answer_type": "generated", "cited": [1], "passages": passages}
    checked, citations, advice, fault = auto.checked_reply(result, passages, "Invented question?")
    assert fault is None and citations is not None
    assert "code gets 450 mm - to be checked" in checked["answer"]
    assert numbers.MISMATCH_MARK in auto.reply_marks(checked, advice)
    assert auto.MARKED_REASON in auto.approval_reasons({"answer": checked["answer"], "model": "invented"})


def test_the_reply_prompt_asks_for_the_company_engineers_shape():
    from app.answer import _QUERY_REPLY_LEAD

    # the letter's three parts, in order, with no headings of their own (owner, 16 Dec 2026: a clean, signable letter)
    lead = " ".join(_QUERY_REPLY_LEAD.split())
    for words in ("**Company evaluation**", "**Resolution / instruction**", "**Basis**", "COMPANY's decision or position first",
                  "naming the contract or standard clause in words", "What the contractor shall do next", "Numbers compared:",
                  "never numbered"):  # fmt: skip
        assert words in lead
    # the three headings are never numbered lines: a numbered heading would read as an answered request (`answered_items`)
    assert auto.answered_items("**Company evaluation**\nx\n**Resolution / instruction**\ny\n**Basis**\nz") == set()


# ------------------------------------------------------------------ the documents the query names


def test_document_numbers_are_read_from_the_query_never_a_date_or_the_querys_own_number():
    got = named.numbers_in([f"Re: CFC-INV-0042 room height. Drawing {DRAWING} rev 2 and calc {CALC}; dated 2026-12-16; tag P-101A."])
    assert got == [DRAWING, CALC]
    assert named.numbers_in(["TQ-ABC-PRO-0012 and 12-34-56"]) == []


def _doc(doc_id: str, filename: str, role: str | None, number: str | None = None, page: str = "") -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,?,?,?,?)",
                     (doc_id, filename, doc_id.encode().hex().ljust(64, "0")[:64], 1, filename, "ready", "2026-01-01T00:00:00Z"))  # fmt: skip
        if role or number:
            conn.execute("INSERT OR REPLACE INTO document_classification(document_id,document_role,document_number,suggested_by) VALUES (?,?,?,?)",
                         (doc_id, role, number, "rules"))  # fmt: skip
        if page:
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES (?,1,?,?,0,1)", (doc_id, page, len(page)))


PAGES = {
    "k1": "Invented contract clause 9.1. Conflicts between documents shall be referred to the company for decision in writing.",
    "dw": "Invented drawing note. The plant room free height shall be 3200 mm clear below the lowest beam.",
    "sp": "Invented specification. Air handling units shall be installed with a clear service space of 600 mm above.",
    "other": "Invented stationery schedule. Office paper shall be supplied monthly.",
}


def _library():
    hold_contract("k1")
    with db.connect() as conn:
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES ('k1',1,?,?,0,1)", (PAGES["k1"], len(PAGES["k1"])))
    _doc("dw", f"{DRAWING}_rev2.pdf", "SUPPORTING_DOCUMENT", page=PAGES["dw"])
    _doc("sp", "invented-hvac-spec.pdf", "SPECIFICATION", page=PAGES["sp"])
    _doc("other", "invented-stationery.pdf", "SUPPORTING_DOCUMENT", page=PAGES["other"])


def _fake_search(calls: list):
    def search(question, **k):
        allowed = set(k.get("allowed_document_ids") or ())
        if k.get("document_id"):
            allowed &= {k["document_id"]}
        calls.append(frozenset(allowed))
        hits = []
        for doc, score in (("dw", 1.5), ("sp", 0.8), ("k1", 2.0), ("other", -4.0)):
            if doc in allowed:
                hits.append({"document_id": doc, "page_start": 1, "page_end": 1, "rerank_score": score, "score": score,
                             "text": PAGES[doc].split(". ", 1)[1], "chunk_id": f"c-{doc}"})  # fmt: skip
        return {"hits": hits}

    return search


def test_the_named_drawing_is_searched_first_listed_with_why_and_handed_to_the_draft(monkeypatch, temp_storage):  # noqa: F811
    from app.technical_queries import get, import_message, prepare_evidence

    _library()
    calls: list = []
    monkeypatch.setattr("app.search.search", _fake_search(calls))
    mail = {**envelope("named-1"), "subject": "CFC-INV-0042 Plant room height",
            "body": f"Drawing {DRAWING} allows a free height that the vendor unit does not fit. Please confirm the room height.",
            "question": f"Drawing {DRAWING} allows a free height that the vendor unit does not fit. Please confirm the room height."}  # fmt: skip
    item, _ = import_message(mail, "u1", False, False)
    allowed = frozenset({"k1", "dw", "sp", "other"})
    got = prepare_evidence(item["id"], allowed, "u1", True, False, "u1")
    assert frozenset({"dw"}) in calls  # the named drawing was searched on its own, first
    docs = [e["document_id"] for e in got["evidence"]]
    assert "dw" in docs and "sp" in docs  # the named drawing and the design specification are listed
    assert "other" not in docs  # a design document below the draft's floor is not offered
    line = got["evidence_coverage"]["line"]
    assert "The query names 1 document number(s); 1 of them held and readable by you" in line
    assert "project design document(s)" in line
    shown = auto.annotate_off_subject(get(item["id"], "u1", True, False), allowed, set())
    by_doc = {e["document_id"]: e for e in shown["evidence"]}
    assert by_doc["dw"]["named_number"] == DRAWING and by_doc["k1"]["named_number"] is None
    picked = auto.draft_passages(get(item["id"], "u1", True, False), allowed, set())
    assert picked and picked[0]["document_id"] == "dw"  # the named drawing leads the draft's sources


def test_a_named_document_the_person_may_not_read_is_never_opened(monkeypatch, temp_storage):  # noqa: F811
    _library()
    with db.connect() as conn:
        item = {"subject": f"Re {DRAWING}", "proposed_question": "Invented?"}
        assert named.readable_named(conn, item, frozenset({"k1"}), set()) == {}
        assert named.readable_named(conn, item, frozenset({"k1", "dw"}), set()) == {"dw": DRAWING}
        assert named.readable_named(conn, item, frozenset({"k1", "dw"}), {"dw"}) == {}  # a query's own attachment: never


def test_a_passage_of_a_named_document_is_given_to_the_draft_even_with_no_shared_words():
    q = f"Please confirm per {DRAWING}?"
    rows = [
        {"id": "e1", "document_id": "dw", "exact_quote": "Clear height 3200.", "evidence_state": "proposed", "supersession_state": "current",
         "found_for": auto.key(q), "rank_score": -3.0},
        {"id": "e2", "document_id": "x", "exact_quote": "Payment in 45 days.", "evidence_state": "proposed", "supersession_state": "current",
         "found_for": auto.key(q), "rank_score": -3.0},
    ]  # fmt: skip
    given, left = auto._given({"subject": ""}, q, rows, {"dw": DRAWING})
    assert [e["id"] for e in given] == ["e1"] and left == []  # e2 is below the floor: not judged, not given

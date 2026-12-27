"""COMPANY's own words in a form that comes in filled are never in any request to the Claude app, from the reading of the question to the letter
(owner, 24 Dec 2026, "Draft a reply every time"; two reviews the same day). Invented forms and words; the app is played, no model, no network."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app import claude_host, claude_only, db
from app import correspondence as C
from app import technical_queries as tq
from app import technical_query_company_words as W
from app import technical_query_files as F
from app import technical_query_material as M
from tests.test_tq_bundle_split import PRE, _pdf, _queries, store  # noqa: F401 - `store` is the fixture
from tests.test_tq_files_split import EVAL, _form, _mail, _word

BOX2 = "COMPANY RESOLUTION/INSTRUCTION TO PROCEED ACCORDING TO EVALUATION"
ASK = "Please confirm which lining is needed for the tank and whether the roof may be flat?"
SECRET = "COMPANY confirms that the purple varnish is\nnot required and the drawing AB-77-XYZ stands."
SHORT = "Use purple varnish."
ASKING = SECRET + "\nCONTRACTOR is requested to confirm the purple varnish thickness. Can CONTRACTOR confirm the purple colour?"
FLAT = SECRET.replace("\n", " ")
COPY = _pdf([f"{ASK}\n{EVAL}\n{SECRET}\nQuery Closed: Yes / No"])
CASES = {
    "pdf": ({"x.pdf": _form("CFC-00908", ASK, SECRET)}, {}),
    "word": ({"x.docx": _word("CFC-00908", ASK, FLAT)}, {}),
    "one box of two": ({"x.docx": _word("CFC-00908", ASK, FLAT, BOX2, "")}, {}),
    "blank word, filled pdf": ({"x.docx": _word("CFC-00908", ASK), "x.pdf": _form("CFC-00908", ASK, SECRET)}, {}),
    "short words": ({"x.pdf": _form("CFC-00908", ASK, SHORT)}, {}),
    "short words, word": ({"x.docx": _word("CFC-00908", ASK, SHORT)}, {}),
    "a copy without a number": ({"x.pdf": _form("CFC-00908", ASK, SECRET), "copy.pdf": COPY}, {}),
    "a copy named as an enclosure": ({"x.pdf": _form("CFC-00908", ASK, SECRET), f"{PRE}CFC-00908 Attachment_1.pdf": COPY}, {}),
    "in the e-mail": ({"x.pdf": _form("CFC-00908", ASK, SECRET)}, {"body": f"{ASK}\n{EVAL}\n{FLAT}\n{BOX2}\n{SHORT}"}),
}


def _read(query_id: str) -> list[str]:
    """The pages of the query's files as the app reads them when a file comes in; the documents' ids."""
    with db.connect() as conn:
        rows = conn.execute("SELECT a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id WHERE m.query_id=? AND a.split_at IS NULL", (query_id,)).fetchall()
        for (doc,) in rows:
            conn.execute("DELETE FROM pages WHERE document_id=?", (doc,))
            for n, text in enumerate(F.pages_of(doc), 1):
                conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES(?,?,?,99,1)", (doc, n, text))
            conn.execute("UPDATE documents SET status='ready',page_count=1 WHERE id=?", (doc,))
    return [r[0] for r in rows]


def _query(name: str, subject: str = "Response") -> tuple[str, list[str]]:
    files, more = CASES[name]
    first = _mail(subject, files, **more)
    F.split_query(first)
    query_id = _queries().get(f"{PRE}CFC-908") or first
    return query_id, _read(query_id)


@pytest.fixture()
def app(monkeypatch):
    """The connected Claude app: every request it is given is kept whole; it finds each line that asks and ends the look-through at once."""
    from app import technical_query_pictures
    from app.aim_review import host_queue
    from app.config import settings

    sent: list[str] = []
    for name in ("aim_mcp_host_enabled", "technical_query_mcp_enabled", "technical_query_agent_enabled", "technical_query_decide_first_enabled"):
        monkeypatch.setattr(settings, name, True)
    monkeypatch.setattr(claude_only, "_LOCAL_FOR_TESTS", False)  # as the running app: every step asks the Claude app
    lane = settings.data_dir / "lane"
    monkeypatch.setattr(claude_host, "queue_dir", lambda data_dir=None: lane)
    host_queue.touch_alive(lane)
    monkeypatch.setattr(technical_query_pictures, "enqueue", lambda *a, **k: False)

    def reason(self, packet, cancel=None):
        said = json.dumps([packet.system, packet.prompt, getattr(packet, "messages", None)], default=str)
        sent.append(said)
        blocks, text = (), "{}"
        if getattr(packet, "tools", None):
            point = {"point": "Which lining?", "sources": [], "answered": False, "open_because": "paper_not_held"}
            blocks = ({"type": "tool_use", "id": f"c{len(sent)}", "name": "finish", "input": {"points": [point]}},)
        elif "Page text:" in packet.prompt:
            text = json.dumps({"questions": [ln for ln in packet.prompt.splitlines() if "?" in ln or "requested" in ln]})
        return SimpleNamespace(text=text, content_blocks=blocks, finish_reason="tool_use" if blocks else "stop", model_tag="invented", usage={})

    monkeypatch.setattr(claude_host.HostProvider, "reason", reason)
    return sent


@pytest.mark.parametrize("subject", ["Response", f"{PRE}CFC-00908 Response"])
@pytest.mark.parametrize("name", CASES)
def test_no_request_of_a_whole_draft_holds_a_word_of_companys(name, subject, app):
    from fastapi import HTTPException

    from app.access import AccessScope
    from app.api import technical_queries as api
    from tests.test_tq_g_feature_off import REVIEWER

    query_id, docs = _query(name, subject)
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) VALUES ('book','book.pdf','bb',1,'/nowhere/book.pdf','ready','x',1)")
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES('book',1,'The tank shall be lined with blue rubber.',40,1)")
        conn.execute("INSERT INTO document_classification(document_id,document_role,suggested_by) VALUES('book','CONTRACT_DOCUMENT','rules')")
    readable = frozenset([*docs, "book"])
    tq.prepare_evidence(query_id, readable, "u1", True, True, "u1")
    assert app and any("which lining is needed" in s for s in app)  # the contractor's own question is still read
    item = tq.get(query_id, "u1", True, True)
    assert "purple" not in json.dumps([item["proposed_question"], item["proposed_questions"], item["attachment_context"], item["extracted_question_main"]])
    assert "which lining is needed" in item["proposed_question"]
    with db.connect() as conn:
        assert "purple" not in conn.execute("SELECT attachment_context FROM technical_queries WHERE id=?", (query_id,)).fetchone()[0]
        conn.execute("INSERT INTO query_evidence(id,query_id,document_id,page_start,page_end,exact_quote,quote_hash,supersession_state,evidence_state,created_at) "
                     "VALUES ('e1',?,'book',1,1,'The tank shall be lined with blue rubber.','h','current','verified','x')", (query_id,))  # fmt: skip
    before = len(app)
    try:
        api.generate_query_draft(query_id, AccessScope("u1", readable, capabilities=REVIEWER), api.GenerateDraftIn(engine="claude", document_ids=[]))
    except HTTPException:
        pass  # the played app writes no letter; what it was given is what counts
    assert len(app) > before and any("E-mail 1" in s for s in app[before:])
    assert [s for s in app if "purple" in s.casefold() or "AB-77" in s] == []


@pytest.mark.parametrize("name", CASES)
def test_no_picture_of_a_page_with_companys_words_is_shown(name):
    _query_id, docs = _query(name)
    with db.connect() as conn:
        names = {r[0]: r[1] for r in conn.execute("SELECT document_id, filename FROM query_attachments WHERE document_id IS NOT NULL")}
    filled = [d for d in docs if "purple" in " ".join(F.pages_of(d))]
    assert filled and all(M.form_begun(d) for d in filled), [names[d] for d in filled]
    assert not any(M.form_begun(d) for d in docs if d not in filled)


def test_an_older_query_stored_with_companys_words_is_read_without_them():
    """What was stored stays as it is; the question made again leaves out a request that was COMPANY's."""
    from app.technical_query_jobs import composed_question

    query_id, _docs = _query("pdf")
    page = f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}\nQuery Closed: Yes / No"
    asked = [ASK, "COMPANY confirms that the purple varnish is"]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET attachment_context=?, proposed_questions=?, proposed_question=? WHERE id=?",
                     (json.dumps([{"filename": "x.pdf", "page": 1, "text": page}]), json.dumps([{"question": q, "filename": "x.pdf", "page": 1} for q in asked]), "\n".join(asked), query_id))  # fmt: skip
        assert "purple" not in composed_question(conn, query_id) and "which lining" in composed_question(conn, query_id)
    assert "purple" not in json.dumps(tq.get(query_id, "u1", True, True)["attachment_context"])
    with db.connect() as conn:
        assert "purple" in conn.execute("SELECT attachment_context FROM technical_queries WHERE id=?", (query_id,)).fetchone()[0]


def test_what_is_not_companys_box_stays_whole():
    own = f"{PRE}CFC-908"
    ruling = [f"Code: {PRE}CFC-00111\n{ASK}\n{EVAL}\n{SECRET}\nQuery Closed: Yes"]
    assert W.separate("old.pdf", ruling, own) == ruling  # an earlier query's reply the contractor sent along
    for page in ("5.1 COMPANY Instructions\nCONTRACTOR shall follow them.", "8.4 COMPANY Response\nWithin 14 days.\n8.5 Costs\nNone.", "Response:\nThe vendor accepts the blue lid.",
                 "COMPANY shall review the resolution of the conflict.\nThe lid is blue."):
        assert W.separate("enclosure.pdf", [page], own) == [page] and W.mail(page) == page
        # a loose "Response:" in a file named with the query's number may be the query's own form: not certain, said on the query
        assert W.separate(f"{PRE}CFC-00908 Attachment_1.pdf", [page], own) == (None if page.startswith("Response") else [page])
    empty = [f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\nWrite here\nQuery Closed: Yes / No"]
    assert W.separate("x.pdf", empty, own) == empty
    quoted = f"Hello\n{EVAL}\n{SHORT}\nFrom: invented sender\n{ASK}"
    assert "purple" not in W.mail(quoted) and ASK in W.mail(quoted)


def test_a_picture_in_companys_box_of_a_word_form_is_not_given_and_the_contractors_is(monkeypatch):
    from app import docx_unread as U

    pages = [f"{ASK}\n{EVAL}\n{SHORT}\nQuery Closed: Yes / No"]
    monkeypatch.setattr(U, "parts", lambda path: [U.Part("picture", 1, "", ASK), U.Part("picture", 2, "", EVAL), U.Part("picture", 3, "", SHORT), U.Part("picture", 4, "", "Query Closed: Yes / No")])
    _q, docs = _query("short words, word")
    assert W.closed_parts(docs[0], pages) == {("picture", 2), ("picture", 3)}
    monkeypatch.setattr(U, "parts", lambda path: 1 / 0)
    assert W.closed_parts(docs[0], pages) is None
    read = [{"label": "Picture", "document_id": docs[0], "page_no": 1, "status": "read", "kind": "picture", "part_no": n, "text": f"sketch {n}"} for n in (1, 2)]
    monkeypatch.setattr(M.part_search, "readings_of", lambda *a, **k: read)
    with db.connect() as conn:
        assert "sketch" not in M._attachment(conn, docs[0], 1, "x", "x.docx", f"{PRE}CFC-908")  # not known whose: not given
        monkeypatch.setattr(U, "parts", lambda path: [U.Part("picture", 1, "", ASK), U.Part("picture", 2, "", EVAL)])
        given = M._attachment(conn, docs[0], 1, "x", "x.docx", f"{PRE}CFC-908")
    assert "sketch 1" in given and "sketch 2" not in given and C.REPLY_HIDDEN in given


def test_a_person_sees_companys_words_before_there_is_a_reply():
    query_id, _docs = _query("pdf")
    assert "purple varnish" in F.with_answer({"id": query_id, "drafts": []})["company_text"]
    assert "company_text" not in F.with_answer({"id": query_id, "drafts": [], "attachment_text_hidden": True})


NEW = "Please confirm if green rubber may be used instead?"
CLOSED = "\nQuery Closed: Yes / No"


def _apart(*pages, name="x.pdf"):
    return W.separate(name, list(pages), f"{PRE}CFC-908")


@pytest.mark.parametrize("pages", [
    [f"Code: {PRE}CFC-00908\n{ASK}\nCOMPANY Response (Rev 0):\n{SECRET}\nCONTRACTOR Response (Rev 1):\n{NEW}\nCOMPANY Response (Rev 1):{CLOSED}"],
    [f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}\nCONTRACTOR's further query dated 3 May:\n{NEW}\n{BOX2}{CLOSED}"],
    [f"Code: {PRE}CFC-00908\nTank\n{EVAL}\n{BOX2}", f"Description of the matter\nThe lining of the tank is not made any more.\n{NEW}"],
    [f"Code: {PRE}CFC-00908\nCONTRACTOR QUERY\nCOMPANY RESPONSE\nThe lining is not made any more.\n{NEW}{CLOSED}"],
    [f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}", "and the purple varnish is refused on the roof too.\nNothing else changes."],
])
def test_the_contractors_words_are_never_taken_out_where_it_is_not_certain_whose_they_are(pages):
    """The second reviews of 24 Dec 2026: a rule for every layout took the contractor's new question out of some of them. Nothing is taken out there."""
    apart = _apart(*pages)
    assert apart is None or ("purple" not in " ".join(apart) and (NEW not in " ".join(pages) or NEW in " ".join(apart)))


def test_the_same_words_in_two_boxes_and_each_form_of_a_file_by_its_own_number():
    twice = [f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}{CLOSED}", f"{BOX2}\n{SECRET}{CLOSED}"]
    assert "purple" not in " ".join(_apart(*twice)) and ASK in _apart(*twice)[0]
    same = [f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}{CLOSED}"] * 2
    assert "purple" not in " ".join(_apart(*same))
    ruling = f"Code: {PRE}CFC-00111\n{ASK}\n{EVAL}\nThe old lid was refused by COMPANY.{CLOSED}"
    bound = _apart(same[0], ruling, "Its sketch.")
    assert "purple" not in bound[0] and bound[1:] == [ruling, "Its sketch."]
    assert _apart(ruling, ruling.replace("111", "112")) == [ruling, ruling.replace("111", "112")]


def test_where_it_is_not_certain_no_reply_is_written_by_itself(monkeypatch):
    from app import technical_query_app_draft as D

    asked: list[str] = []
    monkeypatch.setattr(D, "claude_only", lambda: True)
    monkeypatch.setattr(D, "enqueue", lambda q, c: asked.append(q))
    first = _mail("Response", {"x.pdf": _pdf([f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}", "It stays so. Please note the purple roof."]), "y.pdf": _form("CFC-00907", ASK, SECRET)})
    F.split_query(first)
    unsure, sure = _queries()[f"{PRE}CFC-908"], _queries()[f"{PRE}CFC-907"]
    for q in (unsure, sure):
        _read(q)
        assert D.after_preparation(q, {"user_id": "u1"})
    assert asked == [sure] and W.certain(sure) and not W.certain(unsure)
    assert "purple" in F.with_answer({"id": unsure, "draft_note": F.ANSWERED_NOTE})["company_text"]


def test_an_e_mails_new_question_under_a_pasted_answer_stays():
    body = f"Dear all,\nWe refer to your answer.\n{EVAL}\n{SECRET}\n\nThe lining is not made any more.\n{NEW}"
    assert "purple" not in W.mail(body) and NEW in W.mail(body) and W.LEFT_OUT in W.mail(body)
    assert W.mail(f"COMPANY Response: Pending\n{NEW}") == f"COMPANY Response: Pending\n{NEW}"
    assert W.mail(f"COMPANY Response:\nThe blue lid.\n\n{NEW}") == f"COMPANY Response:\n{W.LEFT_OUT}\n\n{NEW}"


def test_a_scan_with_a_stamp_is_read_as_every_other_step_reads_it(monkeypatch):
    _query_id, docs = _query("pdf")
    page = f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}{CLOSED}"
    with db.connect() as conn:
        conn.execute("UPDATE pages SET text='DocuSign Envelope ID: 0-0', needs_ocr=1 WHERE document_id=?", (docs[0],))
        conn.execute("INSERT INTO page_ocr(document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no) VALUES (?, 1, ?, 9, 'x', 'x', 300, 1, 1, '2026-01-01', 1)", (docs[0], page))
        monkeypatch.setattr(M.part_search, "readings_of", lambda *a, **k: [{"label": "Page picture", "document_id": docs[0], "page_no": 1, "status": "read", "text": page}])
        assert "purple" not in M._attachment(conn, docs[0], 1, "x", "x.pdf", f"{PRE}CFC-908")
        conn.execute("DELETE FROM page_ocr")  # not read here: the picture's reading is all there is, and it passes the same rule
        given = M._attachment(conn, docs[0], 1, "x", "x.pdf", f"{PRE}CFC-908")
    assert "purple" not in given and "which lining" in given


@pytest.mark.parametrize("needs_ocr, recognised, closed", [
    (0, f"{SECRET}", True), (0, f"C0MPANY EVALUATI0N\n{SECRET}", True), (0, "same", False), (1, "same", False), (1, f"{EVAL}\n{SECRET}{CLOSED}", True)])
def test_a_form_whose_recognised_text_says_more_than_its_own_words_stays_closed(needs_ocr, recognised, closed):
    _query_id, docs = _query("pdf")
    page = f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{CLOSED}"
    with db.connect() as conn:
        conn.execute("DELETE FROM pages WHERE document_id=? AND page_no<>1", (docs[0],))
        conn.execute("UPDATE pages SET text=?, needs_ocr=? WHERE document_id=?", (page, needs_ocr, docs[0]))
        conn.execute("DELETE FROM page_ocr")
        conn.execute("INSERT INTO page_ocr(document_id, page_no, text, char_count, engine, model, dpi, box_count, seconds, recognised_at, batch_no) VALUES (?, 1, ?, 9, 'x', 'x', 300, 1, 1, '2026-01-01', 1)",
                     (docs[0], page if recognised == "same" else recognised))  # fmt: skip
    assert M.form_begun(docs[0]) is closed


def test_an_earlier_answer_the_contractor_quotes_in_its_own_request_is_the_contractors():
    """Live, 24 Dec 2026: "Client Response:" inside the request of a form with COMPANY's own boxes took the whole request for COMPANY's words."""
    request = f"{ASK}\nClient Response: the blue lining was confirmed in the bid.\nThe contractor cannot buy it any more.\n{NEW}"
    for name in ("x.pdf", "x.docx"):
        empty = f"Code: {PRE}CFC-00908\n{request}\n{EVAL}\n{BOX2}{CLOSED}"
        assert _apart(empty, name=name) == [empty] and C.own_reply([empty])[0] == ""
        filled = _apart(f"Code: {PRE}CFC-00908\n{request}\n{EVAL}\n{SECRET}\n{BOX2}\n{SHORT}{CLOSED}", name=name)
        assert request in filled[0] and "purple" not in filled[0]


def test_no_picture_with_companys_words_is_handed_to_the_reader_of_pictures(monkeypatch):
    from app import docx_unread as U

    _query_id, docs = _query("pdf")
    with db.connect() as conn:
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES(?,2,'The sketch of the tank.',9,1)", (docs[0],))
        assert W.closed_pictures(conn, docs[0], "x.pdf", f"{PRE}CFC-908") == {1}
    _query_id, docs = _query("word")
    monkeypatch.setattr(U, "parts", lambda path: [U.Part("picture", 1, "", ASK), U.Part("picture", 2, "", EVAL)])
    with db.connect() as conn:
        assert W.closed_pictures(conn, docs[0], "x.docx", f"{PRE}CFC-908") == {2}


@pytest.mark.parametrize("pages", [
    [f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}", f"{BOX2}\n{SECRET}\nQuery Closed: Yes / No"],
    [f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\nCOMPANY refuses it.", "The purple varnish is refused on the roof too.\nNothing else changes."],
    [f"Code: {PRE}CFC-00908\n{ASK}\nCOMPANY Response:\n{SECRET}\nCONTRACTOR:\nThe purple varnish is not made any more. {ASK}\nQuery Closed: Yes / No"],
    [f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}\nName:\nSignature:", "The purple varnish is refused on the roof too."],
])
def test_a_file_where_it_is_not_certain_goes_to_no_step_of_the_app(pages, app):
    """The question is read by code, the file is not given, and the query says so: nothing is lost silently."""
    F.split_query(_mail("Response", {"x.pdf": _pdf(pages)}))
    query_id = _queries()[f"{PRE}CFC-908"]
    docs = _read(query_id)
    tq.prepare_evidence(query_id, frozenset(docs), "u1", True, True, "u1")
    item = tq.get(query_id, "u1", True, True)
    assert not any("purple" in s for s in app) and "which lining is needed" in item["proposed_question"]
    assert any(W.NOT_GIVEN in r["line"] for r in item["attachment_reading"])
    with db.connect() as conn:
        given = M.material(conn, query_id, None)[0]
        assert "purple" not in given and W.NOT_GIVEN in given
        assert 1 in W.closed_pictures(conn, docs[0], "x.pdf", f"{PRE}CFC-908")
    assert M.form_begun(docs[0])


@pytest.mark.parametrize("title", ["COMPANY RESPONSE", "Response:"])
@pytest.mark.parametrize("number", ["", f"Code: {PRE}CFC-OO9O8", f"Code: {PRE}CFC-00111"])
def test_the_querys_own_form_is_known_by_its_file_name_too(title, number):
    """Third review of 24 Dec 2026: a form whose number is only in its file name was given whole."""
    page = f"{number}\n{ASK}\n{title}\n{SECRET}{CLOSED}"
    apart = _apart(page, name=f"{PRE}CFC-00908.pdf")
    assert apart is None if "111" in number else "purple" not in apart[0] and ASK in apart[0]


@pytest.mark.parametrize("name", ["_Replied", " Tank lining", "-COMPANY Response"])
@pytest.mark.parametrize("number", ["", f"Code: {PRE}CFC-OO9O8", f"Code: {PRE}CFC-00111"])
def test_a_file_that_starts_with_the_querys_number_is_never_given_whole(name, number):
    page = f"{number}\n{ASK}\nResponse:\n{SECRET}{CLOSED}"
    assert _apart(page, name=f"{PRE}CFC-00908{name}.pdf") is None and "purple" not in W.before_the_boxes([page])[0]


@pytest.mark.parametrize("title", ["CONTRACTOR:", "CONTRACTOR (3 May):", "CONTRACTOR", "Contractor Statement:"])
def test_the_contractor_writing_on_in_companys_box_is_not_certain(title):
    page = f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}\n{title}\nIt is not made any more.\nCOMPANY to confirm if green is acceptable.\n{BOX2}{CLOSED}"
    assert _apart(page) is None
    assert _apart(page.replace(title, "CONTRACTOR shall proceed as follows: no change.")) is not None


@pytest.mark.parametrize("words", [ASKING, "The purple varnish stays. Please amend the reference in the form.", "It is not made any more.\nCOMPANY to confirm if green is acceptable."])
def test_nothing_is_taken_out_without_a_word_to_the_person(words, app):
    """COMPANY's answers ask for things too (live, 24 Dec 2026), and so may the contractor in COMPANY's box: no list of words tells them apart, so it is said."""
    F.split_query(_mail("Response", {"x.pdf": _pdf([f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{words}{CLOSED}"])}))
    query_id = _queries()[f"{PRE}CFC-908"]
    docs = _read(query_id)
    tq.prepare_evidence(query_id, frozenset(docs), "u1", True, True, "u1")
    item = tq.get(query_id, "u1", True, True)
    assert W.certain(query_id) and not any(words in s for s in app)
    assert any(r["line"] == f"x.pdf: {W.TAKEN_OUT}" for r in item["attachment_reading"])
    assert W.said_of([], [f"{EVAL}\n{SECRET}\n\n{NEW}"], None) == [f"an e-mail of this query: {W.TAKEN_OUT}"] and W.said_of([], [NEW, None], None) == []


def test_the_contractors_quote_and_companys_boxes_on_two_pages():
    pages = [f"Code: {PRE}CFC-00908\n{ASK}\nClient Response: the blue lining was confirmed.\n{NEW}", f"{EVAL}\n{BOX2}\nPrepared by:{CLOSED}"]
    assert _apart(*pages) == pages and W.before_the_boxes(pages)[0] == pages[0]


@pytest.mark.parametrize("body", [f"> COMPANY Response:\n> The purple lid.\nThe rubber is not made any more.\n{NEW}", f"COMPANY Response:\nThe purple lid.\nCONTRACTOR: it is not made any more. {NEW}"])
def test_an_e_mails_box_ends_with_its_quoting_or_at_the_contractor(body):
    assert "purple" not in W.mail(body) and NEW in W.mail(body)
    loose = f"COMPANY Response:\nThe purple lid.\nThe rubber is not made any more.\n{NEW}"
    assert W.mail(loose) == loose  # never lost: left whole


def test_a_form_that_prints_two_numbers_is_the_querys_own_in_any_order():
    tq_no, own = f"TQ No: {PRE}TQ-00050", f"CFC No: {PRE}CFC-00908"
    for head in (f"{tq_no}\n{own}", f"{own}\n{tq_no}"):
        apart = _apart(f"{head}\n{ASK}\n{EVAL}\n{SECRET}{CLOSED}")
        assert "purple" not in apart[0] and ASK in apart[0]
        assert "purple" not in " ".join(_apart(f"{own}\n{tq_no}\n{ASK}", f"{head}\n{EVAL}\n{SECRET}{CLOSED}"))
    assert _apart(f"{own}\n{ASK}", f"{tq_no}\n{EVAL}\n{SECRET}{CLOSED}") is None


def test_two_files_of_one_name_are_two_files():
    """Live, 24 Dec 2026: the same empty form attached twice was read as one file, its foot as words on every page."""
    empty = f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{BOX2}{CLOSED}\nName:\nSignature:\nForm 12 of the clerk of works"
    own = f"{PRE}CFC-908"
    twice = [{"filename": "x.docx", "page": 1, "text": empty}] * 2
    assert W.context(twice, own) == twice and W.for_the_app(twice, own) == (twice, set()) and W.said_of(twice, [], own) == []
    second = [twice[0], {"filename": "x.docx", "page": 1, "text": empty.replace(ASK, NEW)}]
    assert W.for_the_app(second, own)[0] == second


def test_a_picture_that_is_not_given_is_said_on_the_query(monkeypatch):
    """Fourth review of 24 Dec 2026: a sketch after an empty last box, and a scan known only from its picture, were left out without a word."""
    from app import docx_unread as U

    monkeypatch.setattr(U, "parts", lambda path: [U.Part("picture", 1, "", BOX2)])
    F.split_query(_mail("Response", {"x.docx": _word("CFC-00908", ASK, "", BOX2, "")}))
    query_id = _queries()[f"{PRE}CFC-908"]
    docs = _read(query_id)
    tq.prepare_evidence(query_id, frozenset(docs), "u1", True, True, "u1")
    said = [r["line"] for r in tq.get(query_id, "u1", True, True)["attachment_reading"]]
    assert f"x.docx: {W.PICTURES_OUT}" in said and W.certain(query_id)
    page = f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}\nCONTRACTOR:\nIt hits the crane.\n{BOX2}{CLOSED}"
    monkeypatch.setattr(M.part_search, "readings_of", lambda conn, doc, *a, **k: [{"label": "Page", "document_id": doc, "page_no": 1, "status": "read", "text": page}])
    assert not W.certain(query_id) and "which lining" in W.reading(page, f"{PRE}CFC-908") and "purple" not in W.reading(page, f"{PRE}CFC-908")
    assert any(W.PICTURES_OUT in r["line"] for r in tq.get(query_id, "u1", True, True)["attachment_reading"])


@pytest.mark.parametrize("empty", ["(blank)", "(blank on this page)", "Write here (placeholder only, no response given)", "[empty]", "Write here"])
def test_a_scan_with_empty_boxes_is_read_whole(empty):
    """Live copy, 24 Dec 2026: the reader of pictures writes "(blank)" for an empty box, and six empty forms read as answered."""
    own = f"{PRE}CFC-908"
    tail = "Name: (blank)\nSignature: (blank)\nFOOTER: Form 12\nMARKS: none seen\nnot understood by the reader: the tag on the tank"
    for boxes in (f"{EVAL}\n{empty}\n{BOX2}\n{empty}", f"{EVAL}: {empty}\n{BOX2}: {empty}", f"{EVAL}\n{BOX2}\n{empty}"):
        page = f"what it is: form\nCode: {PRE}CFC-00908\n{ASK}\n{boxes}\n{tail}"
        assert W.reading(page, own) == page
    filled = f"what it is: form\nCode: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{SECRET}\n{BOX2}\n{empty}\n{tail}"
    assert "purple" not in W.reading(filled, own) and ASK in W.reading(filled, own)
    assert "Blank flanges" not in W.reading(page.replace(empty, "Blank flanges are refused."), own)


ROLES = "POSITION | NAME | DATE | SIGNATURE\nLead | (blank) | (blank) | (blank)\nCOMPANY Rep. | (blank) | (blank) | (blank)"


@pytest.mark.parametrize("boxes", [
    f"{EVAL}: (blank).\n{BOX2}: (blank).\n{ROLES}\nMARKS: none",
    f"{EVAL}: (blank)\n{BOX2}: (blank)\n\nSIGNATURE TABLE: {ROLES}\n\nNote: the clerk keeps this form.\nFOOTER: Form 12 | Page 2 of 2\n\nMARKS: The COMPANY evaluation, resolution and signature fields are empty.",
    "RESPONSE\nResponse text: Write here (placeholder only, no response given)\nQuery Closed: [ ] Yes / [ ] No (neither ticked)\n" + ROLES + "\n\nFooter: Form 12 | 1",
    f"{EVAL}: (blank on this page).\nFOOTER: Form 12",
    f"{EVAL}: (blank)\n{BOX2}: (blank)\n\nNo crossed-out words seen.",
])
def test_the_shapes_the_reader_really_writes(boxes):
    page = f"what it is: form\nCode: {PRE}CFC-00908\n{ASK}\n{boxes}\nnot understood by the reader: the tag on the tank"
    assert W.reading(page, f"{PRE}CFC-908") == page
    for filled in (page.replace(": (blank)", f": {SECRET}", 1), page.replace("Write here (placeholder only, no response given)", SECRET).replace("(blank on this page).", SECRET)):
        assert "purple" not in W.reading(filled, f"{PRE}CFC-908") or filled == page

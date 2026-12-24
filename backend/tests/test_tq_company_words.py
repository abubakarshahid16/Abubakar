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
    "COMPANY asks": ({"x.pdf": _form("CFC-00908", ASK, ASKING)}, {}),
    "a copy without a number": ({"x.pdf": _form("CFC-00908", ASK, SECRET), "copy.pdf": COPY}, {}),
    "a copy named as an enclosure": ({"x.pdf": _form("CFC-00908", ASK, SECRET), f"{PRE}CFC-00908 Attachment_1.pdf": COPY}, {}),
    "in the e-mail": ({"x.pdf": _form("CFC-00908", ASK, SECRET)}, {"body": f"{ASK}\n{EVAL}\n{FLAT}\n{BOX2}\n{SHORT}\nCan the purple varnish be thinner?"}),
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

    query_id, _docs = _query("COMPANY asks")
    page = f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\n{ASKING}\nQuery Closed: Yes / No"
    asked = [ASK, "CONTRACTOR is requested to confirm the purple varnish thickness."]
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET attachment_context=?, proposed_questions=?, proposed_question=? WHERE id=?",
                     (json.dumps([{"filename": "x.pdf", "page": 1, "text": page}]), json.dumps([{"question": q, "filename": "x.pdf", "page": 1} for q in asked]), "\n".join(asked), query_id))  # fmt: skip
        assert "purple" not in composed_question(conn, query_id) and "which lining" in composed_question(conn, query_id)
    assert "purple" not in json.dumps(tq.get(query_id, "u1", True, True)["attachment_context"])
    with db.connect() as conn:
        assert "purple" in conn.execute("SELECT attachment_context FROM technical_queries WHERE id=?", (query_id,)).fetchone()[0]


def test_what_is_not_companys_box_stays_whole():
    ruling = [f"Code: {PRE}CFC-00111\n{ASK}\n{EVAL}\n{SECRET}\nQuery Closed: Yes"]
    assert W.attachment(None, "old.pdf", ruling, f"{PRE}CFC-908") == ruling  # an earlier query's reply the contractor sent along
    for page in ("5.1 COMPANY Instructions\nCONTRACTOR shall follow them.", "Response:\nThe vendor accepts the blue lid.", "COMPANY shall review the resolution of the conflict.\nThe lid is blue."):
        assert W.attachment(None, "enclosure.pdf", [page], f"{PRE}CFC-908") == [page] and W.mail(page) == page
    empty = [f"Code: {PRE}CFC-00908\n{ASK}\n{EVAL}\nWrite here\nQuery Closed: Yes / No"]
    assert W.attachment(None, "x.pdf", empty, f"{PRE}CFC-908") == empty
    # an empty title at the foot of a page: the next page may be the contractor's question that runs on
    runs_on = [f"{PRE}CFC-00908\nThe lid is blue and\nCOMPANY Response:", "must the hinge be steel as well?\nCOMPANY Response:\nName:"]
    assert W.attachment(None, "x.pdf", runs_on, f"{PRE}CFC-908") == runs_on
    # the older message quoted below a box in an e-mail is not the box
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

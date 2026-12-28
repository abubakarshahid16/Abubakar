"""Second audit of 28 Dec 2026 (invented mails and forms): a query was prepared while its form was still being read, or before its file was stored,
and nothing prepared it again; a correction to an e-mail with several forms was told at none of them. Each test goes the whole way: the mail in,
the reading, the preparation, a server start, the page out."""

from __future__ import annotations

import base64
import json
import time

import pymupdf
import pytest

from app import gmail_client, gmail_worker, ingest, ocr, upload
from app import technical_queries as tq
from app import technical_query_app_draft as D
from app import technical_query_auto as A
from app import technical_query_files as F
from app import technical_query_follow_up as U
from app import technical_query_jobs as J
from app.db import connect
from tests.test_tq_bundle_split import PRE, _pdf, store  # noqa: F401 - `store` is the fixture
from tests.test_tq_files_split import SIX, _queries
from tests.test_tq_files_split import _mail as _package
from tests.test_tq_follow_up import _whole_start

VISIBLE = ("u1", True, True)
ASKED = "Please confirm the flange rating of the invented line."


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


class _Client:
    """One e-mail as Gmail gives it, with one file."""

    def __init__(self, subject: str, name: str, content: bytes):
        body = b"Please see the attached form."
        self.mail = {"id": "m1", "threadId": "t1", "internalDate": str(int(time.time() * 1000)), "labelIds": ["L"], "payload": {
            "mimeType": "multipart/mixed", "headers": [{"name": "From", "value": "eng@vendor.example"}, {"name": "To", "value": "me@co.example"}, {"name": "Subject", "value": subject}],
            "parts": [{"mimeType": "text/plain", "body": {"data": _b64(body), "size": len(body)}},
                      {"mimeType": "application/pdf", "filename": name, "body": {"data": _b64(content), "size": len(content)}, "headers": []}]}}  # fmt: skip

    def message(self, _id):
        return gmail_client.normalize_message(self.mail)

    def raw_message(self, _id):
        return b"raw"


def _take(client) -> str:
    return gmail_worker._process_message(client, "m1", mailbox_id="box", actor_user_id="u1", admin_role=None, label_id="L", mailbox_address="me@co.example")["query_id"]


def _document(query: str) -> str:
    with connect() as conn:
        return conn.execute("SELECT a.document_id FROM query_attachments a JOIN query_messages m ON m.id=a.message_id WHERE m.query_id=?", (query,)).fetchone()[0]


def _read(document: str, status: str = "ready", text: str = ASKED) -> None:
    """What the reading line leaves behind."""
    with connect() as conn:
        conn.execute("UPDATE documents SET status=?, page_count=1 WHERE id=?", (status, document))
        conn.execute("INSERT OR REPLACE INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,1)", (document, f"Code: {PRE}TQ-00901\n{text}", len(text)))


def _next() -> str | None:
    with connect() as conn:
        return J.next_ready(conn)


def _run() -> None:
    J.run_job(_next(), wait_for_review=False)


@pytest.fixture
def line(store, monkeypatch):  # noqa: F811
    """The replies the app was asked for; nothing is written by an AI."""
    asked: list[str] = []

    class Scope:
        readable_with_attachments, user_id, is_admin, unrestricted = frozenset(), "u1", True, True

    monkeypatch.setattr(J, "AUTO_START", False)
    monkeypatch.setattr(D, "claude_only", lambda: True)
    monkeypatch.setattr(D, "enqueue", lambda q, _c: asked.append(q))
    monkeypatch.setattr("app.technical_query_company_words.certain", lambda _q: True)
    monkeypatch.setattr("app.access.scope_for_user", lambda _u: Scope)
    monkeypatch.setattr("app.technical_query_pictures.enqueue", lambda *_a, **_k: None)
    return asked


def _marks(query: str) -> list[str]:
    return A.ready(tq.get(query, *VISIBLE))["marks"]


def test_a_scan_is_waited_for_until_its_words_are_recognised(line, monkeypatch):
    page = pymupdf.open()
    page.new_page().insert_text((60, 60), ASKED, fontsize=14)
    scan = pymupdf.open()
    sheet = scan.new_page()
    sheet.insert_image(sheet.rect, pixmap=page[0].get_pixmap(dpi=60))
    query = _take(_Client(f"{PRE}TQ-00901 Flange", "form.pdf", scan.tobytes()))
    seen = []

    def recognise(document, **_kw):  # the reading line stands right before the recognition of the page
        with connect() as conn:
            seen.append((conn.execute("SELECT status FROM documents WHERE id=?", (document,)).fetchone()[0], _next()))
        raise SystemExit

    monkeypatch.setattr(ocr, "recognise_document", recognise)
    with pytest.raises(SystemExit):
        ingest.IngestionWorker().process(_document(query))
    assert seen == [("partially_searchable", None)] and tq.get(query, *VISIBLE)["evidence_job"]["label"] == J.READING_WORDS
    _read(_document(query))
    _run()
    assert ASKED in tq.get(query, *VISIBLE)["attachment_context"][0]["text"] and line == [query]
    assert J.papers_read_later() == []  # everything was read: nothing is done twice


def test_a_restart_in_the_middle_of_an_import_prepares_the_query_again_with_its_form(line, monkeypatch):
    client, real = _Client(f"{PRE}TQ-00901 Flange", "form.pdf", _pdf(["x"])), upload.ingest

    def stop(*_a, **_k):
        raise KeyboardInterrupt

    monkeypatch.setattr("app.upload.ingest", stop)
    with pytest.raises(KeyboardInterrupt):
        _take(client)
    monkeypatch.setattr("app.upload.ingest", real)
    _whole_start(monkeypatch)
    A.queue_backlog()
    query = next(iter(_queries_of()))
    _run()
    assert line == [query] and tq.get(query, *VISIBLE)["attachment_context"] == []
    tq.add_draft(query, "A reply without the form.", [], [], None, *VISIBLE, model="claude-invented", question="x")
    _take(client)  # the mailbox is read again: the file comes now
    assert J.papers_read_later() == []  # still being read
    _read(_document(query))
    _whole_start(monkeypatch)
    assert J.papers_read_later() == [query] and J.papers_read_later() == []
    assert U.PAPER_BEFORE in _marks(query)
    _run()
    assert ASKED in tq.get(query, *VISIBLE)["attachment_context"][0]["text"] and line == [query, query]
    assert U.to_write(query)
    with connect() as conn:  # the new reply comes a moment later and knows the form
        conn.execute("UPDATE query_drafts SET created_at='2001-01-01T00:00:00Z'")
    A.reopen_for_new_draft(query, *VISIBLE)
    tq.add_draft(query, "A reply with the form.", [], [], None, *VISIBLE, model="claude-invented", question="x")
    with connect() as conn:
        conn.execute("UPDATE query_events SET created_at='2002-01-01T00:00:00Z' WHERE event=?", (U.PAPER_EVENT,))
    assert not U.to_write(query) and U.PAPER_BEFORE not in _marks(query) and J.papers_read_later() == []


def _queries_of() -> list[str]:
    with connect() as conn:
        return [r[0] for r in conn.execute("SELECT id FROM technical_queries")]


@pytest.mark.parametrize("status, model", [("awaiting_review", None), ("approved", "claude-invented"), ("changes_requested", "claude-invented")])
def test_a_persons_reply_or_an_approved_one_stays_and_says_that_a_paper_came_later(line, status, model):
    query = _take(_Client(f"{PRE}TQ-00901 Flange", "form.pdf", _pdf(["x"])))
    document = _document(query)
    _read(document, "failed", "")
    _run()
    tq.add_draft(query, "The reply.", [], [], None, *VISIBLE, model=model, question="x")
    with connect() as conn:
        conn.execute("UPDATE technical_queries SET status=?", (status,))
        if model:
            conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,decision,created_at) SELECT 'd1',query_id,id,?,'2026-12-01T09:00:00Z' FROM query_drafts",
                         ("approve" if status == "approved" else "request_changes",))  # fmt: skip
    _read(document)
    assert J.papers_read_later() == [query] and _next() is None  # nothing is started
    item = tq.get(query, *VISIBLE)
    assert item["status"] == status and len(item["drafts"]) == 1 and line == [query] and U.PAPER_BEFORE in _marks(query)
    assert J.papers_read_later() == []


def test_a_question_a_person_set_gets_its_first_reply_when_the_form_comes_late(line):
    query = _take(_Client(f"{PRE}TQ-00901 Flange", "form.pdf", _pdf(["x"])))
    _read(_document(query), "failed", "")
    _run()
    with connect() as conn:  # the first reply was not written, and a person set the question meanwhile
        conn.execute("UPDATE technical_queries SET edited_question='Which rating?', draft_note='The AI did not write the reply'")
    _read(_document(query))
    assert J.papers_read_later() == [query]
    _run()
    assert line == [query, query] and U.to_write(query)  # asked again when its turn comes (`technical_query_app_draft.write`)


def test_a_reply_written_for_another_person_is_written_again_only_from_what_both_may_read(line, monkeypatch):
    class Scope:
        def __init__(self, user):
            self.readable_with_attachments, self.user_id, self.is_admin, self.unrestricted = frozenset({"both", "secret"} if user == "u1" else {"both"}), user, True, False

    query = _take(_Client(f"{PRE}TQ-00901 Flange", "form.pdf", _pdf(["x"])))
    monkeypatch.setattr("app.access.scope_for_user", Scope)
    with connect() as conn:
        caller = {"allowed": ["both"], "user_id": "u1", "is_admin": True, "unrestricted": False, "no_local_draft": True, "rulings_viewer": {"user_id": "u2", "is_admin": False}, "read": []}
        conn.execute(f"UPDATE {J.TABLE} SET state='done', caller_json=?", (json.dumps(caller),))
    _read(_document(query))
    assert J.papers_read_later() == [query]
    with connect() as conn:
        again = json.loads(conn.execute(f"SELECT caller_json FROM {J.TABLE} WHERE state='queued'").fetchone()[0])
    assert again["allowed"] == ["both"] == again["within"] and again["unrestricted"] is False and again["rulings_viewer"]["user_id"] == "u2" and again["no_local_draft"] is True


def test_a_query_prepared_before_the_record_was_kept_is_not_touched(line):
    query = _take(_Client(f"{PRE}TQ-00901 Flange", "form.pdf", _pdf(["x"])))
    _read(_document(query))
    with connect() as conn:
        conn.execute(f"UPDATE {J.TABLE} SET state='done'")
    assert J.papers_read_later() == [] and tq.get(query, *VISIBLE)["evidence_job"]["state"] == "done"


def test_a_paper_read_while_the_reply_is_being_written_is_said_with_it(line):
    query = _take(_Client(f"{PRE}TQ-00901 Flange", "form.pdf", _pdf(["x"])))
    begun = tq.get(query, *VISIBLE)
    _read(_document(query))
    with connect() as conn:
        assert U.with_note(conn, begun, ["x"]) == [U.PAPER_KEPT, "x"]
        assert U.with_note(conn, tq.get(query, *VISIBLE), ["x"]) == ["x"]


def test_a_correction_to_an_email_with_several_forms_is_said_at_each_form(line):
    package = _package("Forms CFC-1 to 2", SIX)
    with connect() as conn:
        conn.execute("UPDATE query_messages SET provider_thread_id='t1' WHERE query_id=?", (package,))
    F.split_query(package)
    forms = [q for q in _queries().values() if q != package]
    for query in forms:
        tq.add_draft(query, "Invented reply.", [], [], None, *VISIBLE, model="claude-invented", question="x")

    def said() -> set[int]:
        return {sum("in the conversation of the e-mail that brought this form" in m for m in _marks(q)) for q in forms}

    def later(mid: str, body: str) -> None:
        tq.import_message({"provider": "synthetic", "mailbox_id": "box", "provider_message_id": mid, "provider_thread_id": "t1", "from_address": "sender@vendor.example",
                           "subject": "RE: Forms CFC-1 to 2", "body": body, "received_at": "2026-12-09T08:00:00Z"}, *VISIBLE)  # fmt: skip

    assert len(forms) > 1 and said() == {0}
    later("m8", "Thank you.")
    assert said() == {0}
    later("m9", "Correction for the second form: the tank is 80 m3, not 50 m3.")
    assert said() == {1} and "(2026-12-09)" in " ".join(_marks(forms[0]))
    with connect() as conn:  # it brought a form of its own too, which got its own query: its words still count
        conn.execute("INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,created_at,split_at) SELECT 'a9',id,'f.pdf','application/pdf',1,'x','x' "
                     "FROM query_messages WHERE provider_message_id='m9'")  # fmt: skip
    assert said() == {1}

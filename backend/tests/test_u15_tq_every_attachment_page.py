"""Every page of a query's attachment is read for questions, up to ATTACHMENT_PAGES_READ (lead-4, 26 Nov 2026: 5 pages left half of the
found-question attachments' pages unread); past it the page says which pages were not read AND why. Invented pages only."""

from __future__ import annotations

from app import db, technical_queries
from app.technical_queries import import_message, link_attachment, prepare_evidence

from .test_technical_queries import (  # noqa: F401 - the fixture is used by name
    envelope,
    hold_contract,
    temp_storage,
)


def _query_with_pages(monkeypatch, pages: int):
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) VALUES (?,?,?,?,?,?,?,?)",
            ("form-pdf", "form.pdf", "d" * 64, 1, "form.pdf", "ready", "2026-01-01T00:00:00Z", pages),
        )
        for n in range(1, pages + 1):
            text = f"Invented request {n}: please confirm the invented value on page {n}?"
            conn.execute(
                "INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES (?,?,?,?,?,?)",
                ("form-pdf", n, text, len(text), 0, 1),
            )
    payload = envelope("form-pages")
    payload["body"] = "Please see attached."
    payload["question"] = None
    item, _ = import_message(payload, "u1", False, False)
    link_attachment(item["id"], item["messages"][0]["attachments"][0]["id"], "form-pdf", "u1", "u1", True, False)
    hold_contract("contract-1")
    # the model lists the request printed on the page it reads
    monkeypatch.setattr("app.technical_query_questions._ask", lambda page_text: [page_text])
    monkeypatch.setattr("app.search.search", lambda question, **kwargs: {"hits": []})
    return prepare_evidence(item["id"], frozenset({"form-pdf", "contract-1"}), "u1", True, False, "u1")


def test_a_seven_page_form_is_read_to_its_last_page_and_its_page_seven_request_is_proposed(monkeypatch):
    result = _query_with_pages(monkeypatch, 7)
    assert [p["page"] for p in result["attachment_context"]] == [1, 2, 3, 4, 5, 6, 7]
    assert [p["page"] for p in result["proposed_questions"]] == [1, 2, 3, 4, 5, 6, 7]
    assert result["attachment_reading"][0]["line"] == "query.pdf: pages 1 to 7 of 7 read."


def test_past_the_limit_the_page_says_which_pages_were_not_read_and_why(monkeypatch):
    monkeypatch.setattr(technical_queries, "ATTACHMENT_PAGES_READ", 3)
    result = _query_with_pages(monkeypatch, 5)
    assert [p["page"] for p in result["attachment_context"]] == [1, 2, 3]
    assert result["attachment_reading"][0]["line"] == (
        "query.pdf: pages 1 to 3 of 5 read; pages 4 to 5 were not read: the reading stops at 3 pages per attachment."
    )


def _doc(doc_id: str, filename: str, text: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) VALUES (?,?,?,?,?,?,?,?)",
            (doc_id, filename, doc_id[0] * 64, 1, filename, "ready", "2026-01-01T00:00:00Z", 1),
        )
        conn.execute(
            "INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES (?,?,?,?,?,?)",
            (doc_id, 1, text, len(text), 0, 1),
        )


def _thread(monkeypatch):
    for n, (doc_id, name) in enumerate([("aaa-first", "first.pdf"), ("bbb-later", "later.pdf"), ("ccc-ours", "ours.pdf")], 1):
        _doc(doc_id, name, f"Please confirm invented point {n}?")
        payload = envelope(f"thread-mail-{n}")
        payload["body"], payload["question"] = "Please see attached.", None
        payload["attachments"] = [{"filename": name, "media_type": "application/pdf", "size_bytes": 1}]
        payload["received_at"] = f"2026-01-0{n}T00:00:00Z"
        item, _ = import_message(payload, "u1", False, False)
        mail = next(m for m in item["messages"] if m["attachments"] and m["attachments"][0]["filename"] == name)
        link_attachment(item["id"], mail["attachments"][0]["id"], doc_id, "u1", "u1", True, False)
        if name == "ours.pdf":
            with db.connect() as conn:
                conn.execute("UPDATE query_messages SET is_inbound=0 WHERE id=?", (mail["id"],))
    assert len({m["id"] for m in item["messages"]}) == 3  # one thread, one query
    hold_contract("contract-1")
    monkeypatch.setattr("app.technical_query_questions._ask", lambda page_text: [page_text])
    monkeypatch.setattr("app.search.search", lambda question, **kwargs: {"hits": []})
    return prepare_evidence(item["id"], frozenset({"aaa-first", "bbb-later", "ccc-ours", "contract-1"}), "u1", True, False, "u1")


def test_a_paper_sent_with_a_later_mail_of_the_thread_is_read_and_our_own_reply_s_is_not(monkeypatch):
    result = _thread(monkeypatch)
    assert sorted(p["filename"] for p in result["attachment_context"]) == ["first.pdf", "later.pdf"]
    assert sorted(r["filename"] for r in result["attachment_reading"]) == ["first.pdf", "later.pdf"]


def test_in_a_benchmark_a_later_mail_s_paper_is_held_out_of_the_context_and_the_proposals_and_counted(monkeypatch):
    """16 Dec 2026: a later e-mail can carry the reply under test, so a benchmark never reads its attachments for the question."""
    from app.config import settings

    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    result = _thread(monkeypatch)
    assert [p["filename"] for p in result["attachment_context"]] == ["first.pdf"]
    assert [q["filename"] for q in result["proposed_questions"]] == ["first.pdf"]
    assert [r["filename"] for r in result["attachment_reading"]] == ["first.pdf", ""]
    assert result["attachment_reading"][1]["line"].startswith(
        "1 attachment(s) of later e-mails were not read: the benchmark holds out"
    )

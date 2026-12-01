"""Project correspondence is recognised automatically on upload (owner, 2 Dec 2026: permanent ingestion). The kind and number come from
the file name or first page; the reply state from the form; an open TQ / CFC joins the work queue once per number; an approved COMPANY
reply never opens one; a held-out number is out of every scope from the upload on. Invented forms, numbers and names only."""

from __future__ import annotations

import pytest

from app import access, correspondence, correspondence_store, db
from app import technical_queries as tq
from app.api import correspondence as api
from app.config import settings
from tests.test_tq_g_feature_off import (
    storage,  # noqa: F401 - storage: the autouse database fixture
)

HEADER = "invented works project\ntechnical query\ncode: PRJ-CTR-CMP-TQ-00042\nrev. 00\nsubject: pro_gen_invented pump seal question\n"
FOOTER = "note: if this tq results in schedule impact a change order is raised\n"
QUESTION = "contractor requests company to confirm whether the invented seal plan may be used for the invented pump in the cooling service.\n"
LABELS = "responsible engineer\nsr. project engineer\nsr. operation rep.\nxxxxxx\ncompany rep.\nxxxxxx\n"


def _form(reply: str = "write here", block: str = LABELS) -> list[str]:
    page1 = (
        HEADER
        + "page 1 of 2\n"
        + QUESTION
        + "prepared\nname: invented person\ndate: 11/13/26\nsignature:\n"
    )
    page2 = (
        HEADER
        + "page 2 of 2\nresponse\n"
        + reply
        + "\nquery closed:\nyes /\n no\nposition\nname\ndate\nsignature\n"
        + block
        + FOOTER
    )
    return [page1, page2]


NAME = "TQ TQ-00042 - PRJ-CTR-CMP-TQ-00042.pdf"


@pytest.fixture(autouse=True)
def queue_on(storage, monkeypatch):  # noqa: F811 - after the database fixture
    monkeypatch.setattr(tq, "enabled", lambda: True)
    tq.ensure_schema()


def test_the_prefixed_number_is_the_identity_with_leading_zeros_removed():
    item = correspondence.recognise_name(NAME)
    assert (item.kind, item.reference, item.number) == ("TQ", "PRJ-CTR-CMP-TQ-42", "42")
    assert (
        correspondence.recognise_name(
            "CFC CFC-00007 - PRJ-CTR-CMP-CFC-00007.pdf"
        ).reference
        == "PRJ-CTR-CMP-CFC-7"
    )
    assert (
        correspondence.recognise_name("IQ IQ-L-0003 - PRJ-CTR-CMP-IQ-L-0003.pdf").kind
        == "IQ"
    )
    assert (
        correspondence.recognise_name("Letters PRJ-CMP-LTR-0012 - invented.pdf").kind
        == "LETTER"
    )
    assert (
        correspondence.recognise_name("TQ-42 invented.pdf").reference is None
    )  # a bare number is never an identity
    assert correspondence.recognise_name("invented pump datasheet.pdf").kind is None


def test_a_blank_form_with_its_labels_is_unanswered_never_answered():
    assert correspondence.recognise(NAME, _form()).state == "unanswered"
    assert (
        correspondence.recognise(
            NAME, _form(reply="schedule impact\nyes\nno\ncost impact\nyes\nno")
        ).state
        == "unanswered"
    )


def test_a_written_and_dated_company_reply_is_approved_and_an_undated_one_is_not():
    reply = "company confirms the invented seal plan is acceptable for this service, provided the flush line is kept as shown."
    dated = LABELS.replace(
        "xxxxxx\ncompany rep.", "invented engineer\n12/01/26\ncompany rep."
    )
    assert correspondence.recognise(NAME, _form(reply, dated)).state == "approved"
    assert correspondence.recognise(NAME, _form(reply)).state == "reply_unsigned"
    assert (
        correspondence.recognise(NAME, _form("Accepted.", dated)).state == "approved"
    )  # a short decision is a reply


def test_a_scan_is_unread_and_its_number_still_comes_from_the_name():
    item = correspondence.recognise(NAME, ["", " "])
    assert (item.state, item.reference) == ("unread", "PRJ-CTR-CMP-TQ-42")


def test_the_question_is_the_contractors_part_without_page_headers():
    text = correspondence.question_text(_form())
    assert "seal plan may be used" in text and "response" not in text.casefold().split(
        "\n"
    )
    assert "invented works project" not in text  # repeated on every page: set aside


def _document(doc: str, name: str, pages: list[str]) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')",
            (doc, name, doc.ljust(64, "0"), name),
        )
        for n, text in enumerate(pages, 1):
            conn.execute(
                "INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)",
                (doc, n, text, len(text)),
            )


def _queries(ref: str) -> list:
    with db.connect() as conn:
        return conn.execute(
            "SELECT id, status FROM technical_queries WHERE ref_key=?", (ref,)
        ).fetchall()


def test_an_open_form_opens_one_query_once_and_its_paper_is_the_filed_library_document():
    _document("doc_a1", NAME, _form())
    _document("doc_a2", "TQ TQ-00042 - PRJ-CTR-CMP-TQ-00042 (copy).pdf", _form())
    correspondence_store.on_indexed("doc_a1")
    correspondence_store.on_indexed("doc_a2")
    rows = _queries("PRJ-CTR-CMP-TQ-42")
    assert len(rows) == 1 and rows[0]["status"] == "received"
    with db.connect() as conn:
        att = conn.execute(
            "SELECT document_id, filed_at FROM query_attachments"
        ).fetchall()
        actions = dict(
            conn.execute(
                "SELECT document_id, queue_action FROM correspondence_items"
            ).fetchall()
        )
    assert [(a["document_id"], bool(a["filed_at"])) for a in att] == [("doc_a1", True)]
    assert actions == {"doc_a1": "opened", "doc_a2": "linked"}
    assert (
        "doc_a1" in access.unrestricted_scope().allowed_document_ids
    )  # filed, so still searchable


def test_an_approved_reply_closes_only_the_untouched_query_this_import_opened():
    _document("doc_b1", NAME, _form())
    correspondence_store.on_indexed("doc_b1")
    reply = "company confirms the invented seal plan is acceptable for this service, provided the flush line is kept as shown."
    _document(
        "doc_b2",
        NAME.replace(".pdf", " signed.pdf"),
        _form(reply, LABELS.replace("xxxxxx", "11/30/26", 1)),
    )
    correspondence_store.on_indexed("doc_b2")
    assert [r["status"] for r in _queries("PRJ-CTR-CMP-TQ-42")] == ["resolved"]


def test_an_approved_reply_never_changes_a_query_a_person_made():
    item, _ = tq.import_message(
        {"provider": "manual", "provider_message_id": "m-1", "from_address": "invented@example.test", "to_addresses": [],
         "cc_addresses": [], "subject": "PRJ-CTR-CMP-TQ-00042 - invented", "body": "invented"}, None, True, True)  # fmt: skip
    reply = "company confirms the invented seal plan is acceptable for this service, provided the flush line is kept as shown."
    _document("doc_c1", NAME, _form(reply, LABELS.replace("xxxxxx", "11/30/26", 1)))
    correspondence_store.on_indexed("doc_c1")
    assert [(r["id"], r["status"]) for r in _queries("PRJ-CTR-CMP-TQ-42")] == [
        (item["id"], "received")
    ]


def test_a_held_out_number_is_out_of_every_scope_from_upload_and_never_queued():
    assert correspondence_store.hold_out(
        ["PRJ-CTR-CMP-TQ-00042", "TQ-42"], "strict benchmark", None
    ) == {
        "added": ["PRJ-CTR-CMP-TQ-42"],
        "refused": 1,
    }
    _document("doc_d1", NAME, _form())
    correspondence_store.on_upload(
        "doc_d1", NAME
    )  # the name alone, before any page is indexed
    assert "doc_d1" not in access.unrestricted_scope().allowed_document_ids
    correspondence_store.on_indexed("doc_d1")
    assert _queries("PRJ-CTR-CMP-TQ-42") == []
    assert "doc_d1" not in access.unrestricted_scope().readable_with_attachments
    assert correspondence_store.holdout_summary()[0]["documents"] == 1


def test_with_the_work_queue_off_an_open_form_is_recognised_and_not_queued(monkeypatch):
    monkeypatch.setattr(tq, "enabled", lambda: False)
    _document("doc_h1", NAME, _form())
    correspondence_store.on_indexed("doc_h1")
    with db.connect() as conn:
        assert (
            conn.execute("SELECT queue_action FROM correspondence_items").fetchone()[0]
            == "queue_off"
        )


def test_letters_and_iqs_are_recognised_never_queued_and_ordinary_papers_untouched():
    _document(
        "doc_e1",
        "Letters PRJ-CMP-LTR-0012 - invented.pdf",
        ["dear sir, invented letter text about the site visit schedule."],
    )
    _document(
        "doc_e2",
        "invented pump datasheet.pdf",
        ["invented datasheet, response time 5 s"],
    )
    correspondence_store.on_indexed("doc_e1")
    correspondence_store.on_indexed("doc_e2")
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT document_id, kind, queue_action FROM correspondence_items"
        ).fetchall()
    assert _queries("PRJ-CMP-LTR-12") == []
    assert [tuple(r) for r in rows] == [("doc_e1", "LETTER", "not_queued")]


def test_the_way_back_switch_stops_every_step(monkeypatch):
    monkeypatch.setattr(settings, "correspondence_recognition_enabled", False)
    _document("doc_f1", NAME, _form())
    correspondence_store.on_upload("doc_f1", NAME)
    correspondence_store.on_indexed("doc_f1")
    assert _queries("PRJ-CTR-CMP-TQ-42") == []


def test_the_admin_routes_give_counts_only_and_refuse_others():
    from fastapi import HTTPException

    _document("doc_g1", NAME, _form())
    correspondence_store.on_indexed("doc_g1")
    admin = access.unrestricted_scope()
    out = api.correspondence_counts(admin)
    assert out["references"] == {"TQ": 1} and out["rows"][0]["documents"] == 1
    other = access.AccessScope(user_id="u-1", allowed_document_ids=frozenset())
    for call in (
        lambda: api.correspondence_counts(other),
        lambda: api.holdout_list(other),
    ):
        try:
            call()
        except HTTPException as exc:
            assert exc.status_code == 403
        else:
            raise AssertionError("an ordinary user must be refused")

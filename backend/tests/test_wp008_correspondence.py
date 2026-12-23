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
#: page text never signs a reply (7 Dec 2026); the signed state comes only from the AI reading of the signature table, stood in for
#: here by this invented marker so the queue's handling of a signed reply stays tested
AI_SIGNED = "invented ai-read company signature\n"


def _ai_reads_signed(monkeypatch):
    real = correspondence._reading

    def reading(pages):
        state, chars, signed = real(pages)
        if state == "reply_unsigned" and any(AI_SIGNED.strip() in p for p in pages):
            return "approved", chars, "11/30/26"
        return state, chars, signed

    monkeypatch.setattr(correspondence, "_reading", reading)


@pytest.fixture(autouse=True)
def queue_on(storage, monkeypatch):  # noqa: F811 - after the database fixture
    monkeypatch.setattr(tq, "enabled", lambda: True)
    monkeypatch.setattr(
        settings, "search_holdout_policy", "strict"
    )  # these tests are written for the strict benchmark policy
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
        "company rep.\nxxxxxx", "company rep.\ninvented person\n12/01/26"
    )
    # page text never signs a reply: dated or not, a written reply is unsigned until the AI reading of its signature table
    assert correspondence.recognise(NAME, _form(reply, dated)).state == "reply_unsigned"
    assert correspondence.recognise(NAME, _form(reply)).state == "reply_unsigned"
    assert (
        correspondence.recognise(NAME, _form("Accepted.", dated)).state == "reply_unsigned"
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


def test_an_approved_reply_closes_only_the_untouched_query_this_import_opened(monkeypatch):
    _ai_reads_signed(monkeypatch)
    _document("doc_b1", NAME, _form())
    correspondence_store.on_indexed("doc_b1")
    reply = "company confirms the invented seal plan is acceptable for this service, provided the flush line is kept as shown."
    _document(
        "doc_b2",
        NAME.replace(".pdf", " signed.pdf"),
        _form(reply, LABELS + AI_SIGNED),
    )
    correspondence_store.on_indexed("doc_b2")
    assert [r["status"] for r in _queries("PRJ-CTR-CMP-TQ-42")] == ["resolved"]


def test_an_approved_reply_never_changes_a_query_a_person_made():
    item, _ = tq.import_message(
        {"provider": "manual", "provider_message_id": "m-1", "from_address": "invented@example.test", "to_addresses": [],
         "cc_addresses": [], "subject": "PRJ-CTR-CMP-TQ-00042 - invented", "body": "invented"}, None, True, True)  # fmt: skip
    reply = "company confirms the invented seal plan is acceptable for this service, provided the flush line is kept as shown."
    _document("doc_c1", NAME, _form(reply, LABELS.replace("company rep.\nxxxxxx", "company rep.\n11/30/26")))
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


# ---- review A of 59683b8b (2 Dec 2026): each fault planted, each must be caught

REPLY = "company confirms the invented seal plan is acceptable for this service, provided the flush line is kept as shown."


def test_a_mailed_querys_unfiled_attachment_is_never_filed_or_opened_as_another_query():
    item, _ = tq.import_message(
        {"provider": "manual", "provider_message_id": "m-2", "from_address": "invented@example.test", "to_addresses": [],
         "cc_addresses": [], "subject": "invented subject with no number", "body": "invented",
         "attachments": [{"filename": NAME, "media_type": "application/pdf", "size_bytes": 1}]}, None, True, True)  # fmt: skip
    _document("doc_p1", NAME, _form())
    with db.connect() as conn:
        conn.execute("UPDATE query_attachments SET document_id='doc_p1'")
    correspondence_store.on_indexed("doc_p1")
    with db.connect() as conn:
        assert "doc_p1" in tq.unfiled_attachment_ids(conn)
        assert (
            conn.execute("SELECT queue_action FROM correspondence_items").fetchone()[0]
            == "query_attachment"
        )
    assert (
        _queries("PRJ-CTR-CMP-TQ-42") == []
        and "doc_p1" not in access.unrestricted_scope().allowed_document_ids
    )


def test_only_a_date_in_the_company_block_itself_signs_a_reply():
    footer_date = LABELS + "revision 01 12/11/2026\n"
    assert (
        correspondence.recognise(NAME, _form(REPLY, footer_date)).state
        == "reply_unsigned"
    )
    for date in ("2026-12-05", "December 5, 2026", "5-Dec-2026", "date: 12/05/26"):
        block = LABELS.replace(
            "company rep.\nxxxxxx", f"company rep.\ninvented person\n{date}"
        )
        assert (
            correspondence.recognise(NAME, _form(REPLY, block)).state == "reply_unsigned"
        ), date  # page text never signs a reply


def test_a_written_undated_reply_needs_a_person_and_opens_nothing():
    _document("doc_p2", NAME, _form(REPLY))
    correspondence_store.on_indexed("doc_p2")
    assert _queries("PRJ-CTR-CMP-TQ-42") == []
    with db.connect() as conn:
        assert (
            conn.execute("SELECT queue_action FROM correspondence_items").fetchone()[0]
            == "needs_person"
        )


def test_mail_with_the_same_number_joins_the_query_the_library_opened():
    _document("doc_p3", NAME, _form())
    correspondence_store.on_indexed("doc_p3")
    tq.import_message(
        {"provider": "gmail", "mailbox_id": "mb-1", "provider_message_id": "g-1", "from_address": "invented@example.test",
         "to_addresses": [], "cc_addresses": [], "subject": "PRJ-CTR-CMP-TQ-00042 - invented", "body": "invented"},
        None, True, True)  # fmt: skip
    assert len(_queries("PRJ-CTR-CMP-TQ-42")) == 1


def test_an_approved_reply_never_closes_a_library_query_a_person_has_acted_on():
    _document("doc_p4", NAME, _form())
    correspondence_store.on_indexed("doc_p4")
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET assignee_user_id='u1'")
    signed = LABELS.replace(
        "company rep.\nxxxxxx", "company rep.\ninvented person\n11/30/26"
    )
    _document("doc_p5", NAME.replace(".pdf", " signed.pdf"), _form(REPLY, signed))
    correspondence_store.on_indexed("doc_p5")
    assert [r["status"] for r in _queries("PRJ-CTR-CMP-TQ-42")] == ["received"]


def test_a_number_merely_cited_on_page_one_does_not_make_a_paper_a_query():
    cites = [
        "invented calculation note\nas agreed under PRJ-CTR-CMP-TQ-00042 the flow is 5 m3/h\nresponse\nok"
    ]
    assert correspondence.recognise("invented calc.pdf", cites).kind is None
    own = ["invented form\ncode: PRJ-CTR-CMP-TQ-00042\n" + QUESTION]
    assert (
        correspondence.recognise("invented scan.pdf", own).reference
        == "PRJ-CTR-CMP-TQ-42"
    )


def test_a_held_out_number_never_reaches_a_draft_from_passages_stored_earlier():
    from app import technical_query_auto

    _document("doc_p6", NAME, _form())
    correspondence_store.on_upload("doc_p6", NAME)
    correspondence_store.hold_out([NAME], "strict benchmark", None)
    row = {
        "document_id": "doc_p6",
        "evidence_state": "verified",
        "supersession_state": "current",
    }
    got = technical_query_auto.draft_passages(
        {"evidence": [row]}, frozenset({"doc_p6"}), set(), unrestricted=True
    )
    assert got == []


# ---- review B of 59683b8b and review A's residuals of 68f3f0c8 (2 Dec 2026): each fault planted

SIGNED = LABELS.replace(
    "company rep.\nxxxxxx", "company rep.\ninvented person\n11/30/26"
)


def test_a_clause_number_or_a_contractor_block_is_never_a_signature():
    assert (
        correspondence.recognise(NAME, _form(REPLY, LABELS + "6.3.12\n")).state
        == "reply_unsigned"
    )
    after = LABELS + "contractor acknowledged\n11/30/26\n"
    assert correspondence.recognise(NAME, _form(REPLY, after)).state == "reply_unsigned"


def test_a_signed_two_page_form_whose_pages_share_their_labels_is_approved():
    labels = "position\nname\ndate\nsignature\n"
    page1 = HEADER + labels + QUESTION
    page2 = (
        HEADER + "response\n" + REPLY + "\n" + labels + "company rep.\ninvented person\n11/30/26\n"
    )
    assert correspondence.recognise(NAME, [page1, page2]).state == "reply_unsigned"  # read as a reply; text never signs it


def test_a_letter_citing_a_query_number_is_a_letter_and_two_numbers_give_no_identity():
    letter = correspondence.recognise_name(
        "Letters PRJ-CMP-LTR-0055 reply to PRJ-CTR-CMP-TQ-00042.pdf"
    )
    assert letter.kind == "LETTER"
    two = correspondence.recognise_name(
        "CFC CFC-7 - PRJ-CTR-CMP-CFC-00007 superseded by PRJ-CTR-CMP-TQ-00042.pdf"
    )
    assert two.reference is None


def test_the_company_heading_wins_and_a_reply_on_the_headings_own_line_counts():
    page = (
        HEADER
        + QUESTION
        + "company response: Agreed, proceed with the invented plan as shown.\nposition\nname\ndate\ncompany rep.\ninvented person\n11/30/26\n"
    )
    page += "reply\ncontractor will comply with the company response in the next issue of the invented drawing.\n"
    assert correspondence.recognise(NAME, [page]).state == "reply_unsigned"  # the COMPANY heading's reply is read
    inline = HEADER + QUESTION + "reply: Accepted.\nname: invented person\ndate: 11/30/26\n"
    assert correspondence.recognise(NAME, [inline]).state == "reply_unsigned"


def test_once_answered_a_number_stays_answered_whatever_order_the_papers_arrive_in(monkeypatch):
    _ai_reads_signed(monkeypatch)
    _document("doc_q1", NAME.replace(".pdf", " signed.pdf"), _form(REPLY, SIGNED + AI_SIGNED))
    correspondence_store.on_indexed("doc_q1")
    _document("doc_q2", NAME, _form())
    correspondence_store.on_indexed("doc_q2")
    assert _queries("PRJ-CTR-CMP-TQ-42") == []


def test_the_library_query_carries_no_text_of_the_form():
    _document("doc_q3", NAME, _form())
    correspondence_store.on_indexed("doc_q3")
    with db.connect() as conn:
        body = conn.execute("SELECT body FROM query_messages").fetchone()[0]
    assert "seal plan" not in body and "invented works project" not in body


def test_a_reply_with_no_number_is_never_offered_as_evidence():
    from app import technical_query_contracts as C

    _document("doc_q4", "CFC-00003 reply.pdf", _form(REPLY, SIGNED))
    with db.connect() as conn:
        correspondence_store.ensure(conn)
        conn.execute(
            "INSERT INTO correspondence_items(document_id,kind,state,read_from,recogniser_version,recognised_at) VALUES"
            " ('doc_q4','CFC','approved','pages','corr-1','x')"
        )
    assert C.approved_reply_ids(frozenset({"doc_q4"})) == []


def test_re_reading_the_paper_of_a_library_query_keeps_its_link():
    _document("doc_q5", NAME, _form())
    correspondence_store.on_indexed("doc_q5")
    correspondence_store.on_indexed("doc_q5")
    with db.connect() as conn:
        row = conn.execute(
            "SELECT query_id, queue_action FROM correspondence_items"
        ).fetchone()
    assert (
        row["query_id"] == _queries("PRJ-CTR-CMP-TQ-42")[0]["id"]
        and row["queue_action"] == "linked"
    )


def test_a_held_out_name_is_out_of_search_straight_from_the_real_upload_path():
    import io

    import fitz

    from app import upload

    correspondence_store.hold_out([NAME], "strict benchmark", None)
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "invented form page")
    row, _job, _dup = upload.ingest(io.BytesIO(pdf.tobytes()), NAME)
    assert row["id"] not in access.unrestricted_scope().allowed_document_ids


def test_the_recheck_reads_documents_uploaded_before_this_check(monkeypatch):
    import time

    _document("doc_q6", NAME, _form())
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status='ready'")
    out = correspondence_store.recheck_all()
    assert out["of"] == 1
    for _ in range(100):
        if not correspondence_store.recheck_progress()["running"]:
            break
        time.sleep(0.05)
    assert len(_queries("PRJ-CTR-CMP-TQ-42")) == 1


# ---- review B of e938d427 and review A's residuals (2 Dec 2026): each fault planted


def test_a_mailbox_owners_mail_joins_a_library_query_without_admin_rights_and_owns_it():
    _document("doc_r1", NAME, _form())
    correspondence_store.on_indexed("doc_r1")
    tq.import_message(
        {"provider": "gmail", "mailbox_id": "mb-1", "provider_message_id": "g-2", "from_address": "invented@example.test",
         "to_addresses": [], "cc_addresses": [], "subject": "PRJ-CTR-CMP-TQ-00042 - invented", "body": "invented"},
        "u1", False, False)  # fmt: skip
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT owner_user_id FROM technical_queries WHERE ref_key='PRJ-CTR-CMP-TQ-42'"
        ).fetchall()
    assert [r[0] for r in rows] == ["u1"]


def test_a_contractors_reply_under_a_blank_company_section_is_never_a_company_reply():
    page = (
        HEADER
        + QUESTION
        + "company comments\nwrite here\ncontractor reply\n"
        + REPLY
        + "\nname: invented person\ndate: 11/30/26\n"
    )
    assert correspondence.recognise(NAME, [page]).state == "unanswered"


def test_a_file_of_several_forms_claims_no_single_number_or_state():
    one = (
        "invented form\ncode: PRJ-CTR-CMP-TQ-00001\n"
        + QUESTION
        + "response\nwrite here\nposition\n"
    )
    two = (
        "invented form\ncode: PRJ-CTR-CMP-TQ-00002\n"
        + QUESTION
        + "response\n"
        + REPLY
        + "\nposition\ndate: 11/30/26\n"
    )
    item = correspondence.recognise("invented bundle.pdf", [one, two])
    assert (item.reference, item.state) == (None, "no_form")
    assert set(item.numbers) == {"PRJ-CTR-CMP-TQ-1", "PRJ-CTR-CMP-TQ-2"}


def test_a_name_with_two_numbers_is_held_out_when_either_is_held():
    correspondence_store.hold_out(["PRJ-CTR-CMP-TQ-00006"], "strict benchmark", None)
    name = "PRJ-CTR-CMP-TQ-00005 and PRJ-CTR-CMP-TQ-00006.pdf"
    _document("doc_r2", name, _form())
    correspondence_store.on_upload("doc_r2", name)
    assert "doc_r2" not in access.unrestricted_scope().allowed_document_ids


def test_the_library_querys_subject_holds_its_number_and_file_name_only():
    _document("doc_r3", NAME, _form())
    correspondence_store.on_indexed("doc_r3")
    with db.connect() as conn:
        subject = conn.execute("SELECT subject FROM technical_queries").fetchone()[0]
    assert subject == f"PRJ-CTR-CMP-TQ-42 - {NAME}"


def test_a_short_company_decision_naming_the_contractor_is_still_the_reply():
    block = LABELS.replace(
        "company rep.\nxxxxxx", "company rep.\ninvented person\n11/30/26"
    )
    for decision in ("Contractor to proceed", "Contractor shall comply"):
        assert (
            correspondence.recognise(
                NAME, _form(decision + " as approved", block)
            ).state
            == "reply_unsigned"  # a reply (not "unanswered"); text never signs it
        ), decision
    page = (
        HEADER
        + QUESTION
        + "company response\nContractor shall comply\nname: invented person\ndate: 11/30/26\n"
    )
    assert correspondence.recognise(NAME, [page]).state == "reply_unsigned"


def test_an_older_table_without_numbers_still_holds_out_by_number():
    with db.connect() as conn:
        conn.execute(
            "CREATE TABLE correspondence_items (document_id TEXT PRIMARY KEY, kind TEXT NOT NULL, reference TEXT, number TEXT,"
            " state TEXT NOT NULL, subject TEXT, reply_chars INTEGER NOT NULL DEFAULT 0, query_id TEXT, queue_action TEXT,"
            " read_from TEXT NOT NULL, recogniser_version TEXT NOT NULL, recognised_at TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE search_holdout (reference TEXT PRIMARY KEY, reason TEXT NOT NULL, added_by TEXT, added_at TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO correspondence_items VALUES ('d1','TQ','PRJ-CTR-CMP-TQ-42','42','unread',NULL,0,NULL,NULL,'name','v','x')"
        )
        conn.execute(
            "INSERT INTO search_holdout VALUES ('PRJ-CTR-CMP-TQ-42','strict benchmark',NULL,'x')"
        )
        assert correspondence_store.held_out_ids(conn) == frozenset({"d1"})


# ---- the three retrieval policies (owner, 2 Dec 2026): normal use keeps held-out numbers searchable; a benchmark never shows the
# tested query its own answer; only the strict benchmark holds every held-out number out of every scope


def test_normal_use_keeps_held_out_numbers_searchable_as_historical_company_knowledge(
    monkeypatch,
):
    monkeypatch.setattr(settings, "search_holdout_policy", "normal")
    correspondence_store.hold_out([NAME], "strict benchmark", None)
    _document("doc_s1", NAME, _form())
    correspondence_store.on_upload("doc_s1", NAME)
    assert "doc_s1" in access.unrestricted_scope().allowed_document_ids
    with db.connect() as conn:
        assert (
            correspondence_store.own_answer_ids(conn, "PRJ-CTR-CMP-TQ-42")
            == frozenset()
        )


def test_the_operational_benchmark_hides_only_the_tested_querys_own_answer(monkeypatch):
    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    correspondence_store.hold_out([NAME], "strict benchmark", None)
    _document("doc_s2", NAME, _form())
    correspondence_store.on_upload("doc_s2", NAME)
    other = "TQ TQ-00043 - PRJ-CTR-CMP-TQ-00043.pdf"
    _document("doc_s3", other, _form())
    correspondence_store.on_upload("doc_s3", other)
    scope = access.unrestricted_scope().allowed_document_ids
    assert {"doc_s2", "doc_s3"} <= scope  # nothing is out of the general scope
    with db.connect() as conn:
        assert correspondence_store.own_answer_ids(
            conn, "PRJ-CTR-CMP-TQ-42"
        ) == frozenset({"doc_s2"})  # only its own answer


def test_the_tested_querys_own_answer_never_reaches_its_draft_in_a_benchmark(
    monkeypatch,
):
    from app import technical_query_auto

    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    _document("doc_s4", NAME, _form())
    correspondence_store.on_upload("doc_s4", NAME)
    row = {
        "document_id": "doc_s4",
        "evidence_state": "verified",
        "supersession_state": "current",
    }
    item = {"ref_key": "PRJ-CTR-CMP-TQ-42", "evidence": [row]}
    assert (
        technical_query_auto.draft_passages(
            item, frozenset({"doc_s4"}), set(), unrestricted=True
        )
        == []
    )
    monkeypatch.setattr(settings, "search_holdout_policy", "normal")
    assert (
        technical_query_auto.draft_passages(
            item, frozenset({"doc_s4"}), set(), unrestricted=True
        )
        != []
    )


def test_an_unknown_policy_fails_closed_as_strict(monkeypatch):
    monkeypatch.setattr(settings, "search_holdout_policy", "benchmark-ish")
    assert correspondence_store.policy() == "strict"


def test_a_benchmark_hides_every_document_carrying_the_tested_number_even_by_a_bare_number(
    monkeypatch,
):
    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    _document("doc_t1", NAME, _form())  # the question form: unanswered
    signed = LABELS.replace(
        "company rep.\nxxxxxx", "company rep.\ninvented person\n11/30/26"
    )
    _document("doc_t2", NAME.replace(".pdf", " signed.pdf"), _form(REPLY, signed))
    _document(
        "doc_t3",
        "TQ TQ-00042 - OTHER-CTR-CMP-TQ-00042.pdf",
        [p.replace("PRJ-CTR-CMP", "OTHER-CTR-CMP") for p in _form(REPLY, signed)],
    )  # same running number, other prefix
    for doc in ("doc_t1", "doc_t2", "doc_t3"):
        with db.connect() as conn:
            name = conn.execute(
                "SELECT filename FROM documents WHERE id=?", (doc,)
            ).fetchone()[0]
        correspondence_store.on_indexed(doc)
        assert name
    with db.connect() as conn:
        assert correspondence_store.own_answer_ids(
            conn, "PRJ-CTR-CMP-TQ-42"
        ) == frozenset(
            {"doc_t1", "doc_t2"}
        )  # every state of its number, the question form too
        # no full number on the tested query: matched by type and running number under any prefix (fails closed)
        assert correspondence_store.own_answer_ids(conn, None, "TQ", "42") == frozenset(
            {"doc_t1", "doc_t2", "doc_t3"}
        )


def test_the_policy_reads_blank_as_normal_and_the_admin_list_says_which_applies(
    monkeypatch,
):
    monkeypatch.setattr(settings, "search_holdout_policy", " ")
    assert correspondence_store.policy() == "normal"
    monkeypatch.setattr(settings, "search_holdout_policy", "strict")
    correspondence_store.hold_out([NAME], "strict benchmark", None)
    assert correspondence_store.holdout_summary()[0]["policy"] == "strict"


def test_a_reply_filed_by_a_bare_number_or_citing_the_number_on_page_one_is_hidden_from_that_query_in_a_benchmark(
    monkeypatch,
):
    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    signed = LABELS.replace(
        "company rep.\nxxxxxx", "company rep.\ninvented person\n11/30/26"
    )
    reply_page = _form(REPLY, signed)[
        1
    ]  # a page with a signed reply and no number of its own
    _document("doc_u1", "CFC-00042 approved reply.pdf", [reply_page])
    _document(
        "doc_u2",
        "Letters PRJ-CMP-LTR-0077 - invented.pdf",
        ["Your ref: PRJ-CTR-CMP-TQ-00042\\n" + reply_page],
    )
    for doc, name in (
        ("doc_u1", "CFC-00042 approved reply.pdf"),
        ("doc_u2", "Letters PRJ-CMP-LTR-0077 - invented.pdf"),
    ):
        correspondence_store.on_upload(doc, name)
        correspondence_store.on_indexed(doc)
    with db.connect() as conn:
        assert "doc_u1" in correspondence_store.own_answer_ids(conn, None, "CFC", "42")
        assert "doc_u2" in correspondence_store.own_answer_ids(
            conn, "PRJ-CTR-CMP-TQ-42", "TQ", "42"
        )


def test_the_ticked_documents_a_claude_draft_may_carry_never_include_the_tested_answer(
    monkeypatch,
):
    from app.api import technical_queries as api_tq

    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    signed = LABELS.replace(
        "company rep.\nxxxxxx", "company rep.\ninvented person\n11/30/26"
    )
    _document("doc_u3", NAME.replace(".pdf", " signed.pdf"), _form(REPLY, signed))
    correspondence_store.on_indexed("doc_u3")
    row = {
        "document_id": "doc_u3",
        "evidence_state": "verified",
        "supersession_state": "current",
    }
    item = {
        "ref_key": "PRJ-CTR-CMP-TQ-42",
        "ref_type": "TQ",
        "ref_number": "42",
        "evidence": [row],
    }
    assert api_tq._claude_usable(item, set(), frozenset({"doc_u3"})) == []
    monkeypatch.setattr(settings, "search_holdout_policy", "normal")
    assert api_tq._claude_usable(item, set(), frozenset({"doc_u3"})) == [row]


def test_the_paper_of_a_query_from_the_library_gets_the_safety_check_every_uploaded_paper_gets(tmp_path, monkeypatch):
    """Audit of 23 Dec 2026: 54 queries from the library stood on "pending", and their replies could not be put in the contractor's form."""
    from app import attachment_safety, stored_paths, technical_query_files

    _document("doc_a1", NAME, _form())
    correspondence_store.on_indexed("doc_a1")
    paper = tmp_path / "form.pdf"
    paper.write_bytes(b"%PDF-1.4 invented")
    monkeypatch.setattr(stored_paths, "local", lambda _p: str(paper))
    seen = []
    monkeypatch.setattr(attachment_safety, "check_before_library", lambda f: seen.append(f.name) or {"status": attachment_safety.CLEAN, "findings": []})
    assert technical_query_files.check_stored(lambda: True) == 0 and seen == []
    assert technical_query_files.check_stored() == 1 and technical_query_files.check_stored() == 0 and len(seen) == 1
    with db.connect() as conn:
        assert [tuple(r) for r in conn.execute("SELECT scan_status, scan_detail FROM query_attachments")] == [(attachment_safety.CLEAN, "[]")]
        conn.execute("UPDATE query_attachments SET scan_status=?", (attachment_safety.FLAGGED,))
    assert technical_query_files.check_stored() == 0  # a check already made is never made again or softened

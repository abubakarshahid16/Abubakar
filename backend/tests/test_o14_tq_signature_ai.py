"""A TQ / CFC form's signature table, read as a PICTURE by the connected Claude app (owner, 7 Dec 2026, AI-first). Code checks only that the
date the app reports is written in the reply section; the app's answers here are invented, no app and no network. Invented forms only."""

from __future__ import annotations

import json

import pytest

from app import (
    claude_host,
    correspondence,
    correspondence_signature as S,
    correspondence_store,
    db,
    drawing_pictures,
)
from app import technical_query_contracts as tqc
from app.aim_review import unread
from app.config import settings
from tests.test_tq_g_feature_off import storage  # noqa: F401 - the autouse database fixture

NAME = "CFC CFC-90042 - PRJ-CTR-CMP-CFC-90042.pdf"
HEAD = "invented works project\nchange form\ncode: PRJ-CTR-CMP-CFC-90042\nsubject: invented seal question\n"
QUESTION = "contractor requests company to confirm the invented seal plan may be used in the cooling service.\n"
REPLY = "Agreed, the invented seal plan may be used as proposed in the cooling service.\n"
PAGES = [
    HEAD + "query originator\nname: invented person\nposition: contractor engineer\ndate: 03/11/26\n" + QUESTION,
    HEAD + "company response\n" + REPLY + "position\nname\ndate\nsignature\ncompany rep.\njon doe\n30/11/2026\n",
]
CONTRACTOR_ONLY = [PAGES[0], HEAD + "company response\n" + REPLY + "position\nname\ndate\nsignature\n"]


def _doc(doc: str, pages: list[str], sha: str | None = None) -> None:
    with db.connect() as conn:
        correspondence_store.ensure(conn)
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,?,'ready','x')",
            (doc, NAME, sha or doc.ljust(64, "0"), NAME),
        )
        for n, text in enumerate(pages, 1):
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)", (doc, n, text, len(text)))
        item = correspondence.recognise(NAME, pages)
        correspondence_store._upsert(conn, doc, item, "pages")


def _row(section="reply", party="COMPANY", name=True, date="30/11/2026", role="company rep."):
    return {"section": section, "role": role, "party": party, "name_present": name, "date": date}


def _says(decision, rows, reason="invented reason"):
    return {"company_signed": decision, "rows": rows, "reason": reason}


def _state(doc):
    with db.connect() as conn:
        r = conn.execute("SELECT state, signed_by, reply_date FROM correspondence_items WHERE document_id=?", (doc,)).fetchone()
    return tuple(r)


@pytest.fixture
def app(monkeypatch):
    """The app connected, the document open to a person, a stored PDF with page pictures: the model's answer is set per test."""
    monkeypatch.setattr(settings, "correspondence_signature_ai_enabled", True)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (True, None))
    monkeypatch.setattr(drawing_pictures, "not_eligible", lambda conn, doc: None)
    monkeypatch.setattr(drawing_pictures, "who", lambda conn, doc, user=None: ("u1", "the person who asked"))
    monkeypatch.setattr(unread, "_ref", lambda conn, doc: {"word": False, "path": "invented.pdf", "pages": 2})
    monkeypatch.setattr(S, "_png_pages", lambda path, first, last: [b"png"] * (last - first + 1))
    box = {"answer": None, "asked": 0, "images": 0}

    def ask(doc, images, stopped):
        box["asked"] += 1
        box["images"] = len(images)
        if isinstance(box["answer"], Exception):
            raise box["answer"]
        return box["answer"], "invented-model"

    monkeypatch.setattr(S, "_ask", ask)
    monkeypatch.setattr(S, "_requeue", lambda doc: None)
    return box


# ---- the check code makes

def test_a_company_row_signed_and_dated_in_the_reply_section_is_yes():
    text = correspondence.reply_section(PAGES)[2]
    out = S.judge(_says("yes", [_row()]), text)
    assert (out["decision"], out["reply_date"]) == ("yes", "2026-11-30")  # the latest reading of 30/11/2026


def test_contractor_only_signed_is_no_and_never_upgraded():
    out = S.judge(_says("no", [_row("query originator", "contractor", True, "03/11/26")]), correspondence.reply_section(CONTRACTOR_ONLY)[2])
    assert out["decision"] == "no" and out["reply_date"] is None
    # the app says yes but only a contractor row is signed: unclear, not yes
    out = S.judge(_says("yes", [_row("reply", "contractor", True, "30/11/2026")]), correspondence.reply_section(PAGES)[2])
    assert out["decision"] == "unclear"


def test_a_date_outside_the_reply_section_is_unclear():
    # 03/11/26 is written in the form's head (the originator's date), not in the reply section
    out = S.judge(_says("yes", [_row(date="03/11/26")]), correspondence.reply_section(PAGES)[2])
    assert out["decision"] == "unclear" and "not written in the reply section" in out["reason"]
    # a date that is no date at all, or empty
    for date in ("", "see attached", "soon"):
        assert S.judge(_says("yes", [_row(date=date)]), correspondence.reply_section(PAGES)[2])["decision"] == "unclear"


def test_a_contractor_section_after_the_reply_is_not_the_reply_section():
    pages = [HEAD + "company response\n" + REPLY + "name\ndate\ncompany rep.\njon doe\n01/12/2026\ncontractor reply:\nname\n30/11/2026\n"]
    text = correspondence.reply_section(pages)[2]
    assert "01/12/2026" in text and "30/11/2026" not in text
    assert S.judge(_says("yes", [_row(date="30/11/2026")]), text)["decision"] == "unclear"


def test_an_answer_that_is_not_a_reading_is_unclear():
    for bad in (None, "yes", [], {"company_signed": "maybe", "rows": "x"}, {"rows": []}):
        assert S.judge(bad, "text")["decision"] == "unclear"


# ---- the stored state

def test_yes_signs_the_form_labelled_and_a_confirmation_marks_only_that_form(storage, app):  # noqa: F811
    _doc("d1", PAGES)
    _doc("d2", PAGES)
    assert _state("d1") == ("reply_unsigned", None, None)
    app["answer"] = _says("yes", [_row()])
    assert S.read("d1") == "read"
    assert _state("d1") == ("approved", S.SIGNED_BY, "2026-11-30") and app["images"] == 1
    with db.connect() as conn:
        assert S.reading(conn, "d1")["label"] == S.LABEL
        assert S.unconfirmed_ai_ids(conn, ["d1", "d2"]) == {"d1"}
        assert S.confirm(conn, "d1", "u1") and not S.confirm(conn, "d2", "u1")  # nothing to confirm for a form not read
        assert S.reading(conn, "d1")["label"] == S.CONFIRMED_LABEL and S.unconfirmed_ai_ids(conn, ["d1"]) == frozenset()


def test_contractor_only_and_failures_leave_the_form_unsigned_and_labelled(storage, app):  # noqa: F811
    _doc("d1", CONTRACTOR_ONLY)
    app["answer"] = _says("no", [_row("query originator", "contractor", True, "03/11/26")])
    assert S.read("d1") == "read" and _state("d1")[0] == "reply_unsigned"
    with db.connect() as conn:
        assert S.reading(conn, "d1")["decision"] == "no"
    _doc("d2", PAGES)
    app["answer"] = S._Failed("the Claude app did not answer")
    assert S.read("d2") == "failed" and _state("d2")[0] == "reply_unsigned"
    with db.connect() as conn:
        got = S.reading(conn, "d2")
    assert (got["decision"], got["failed"], got["label"]) == ("unclear", 1, S.LABEL) and "tried again" in got["reason"]
    app["answer"] = _says("yes", [_row()])  # a failed reading is tried again, and a good one is not asked twice
    assert S.read("d2") == "read" and _state("d2")[0] == "approved"
    assert S.read("d2") == "skipped:already read" and app["asked"] == 3


def test_a_refused_document_is_never_signed_and_not_asked_again(storage, app):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = S._Refused("the send gate refused it")
    assert S.read("d1") == "refused" and _state("d1")[0] == "reply_unsigned"
    assert S.read("d1") == "skipped:already read"


def test_access_gate_respected_nothing_asked_without_someone_who_may_open_it(storage, app, monkeypatch):  # noqa: F811
    _doc("d1", PAGES)
    monkeypatch.setattr(drawing_pictures, "who", lambda conn, doc, user=None: None)
    app["answer"] = _says("yes", [_row()])
    assert S.read("d1") == "skipped:no one who may open it" and app["asked"] == 0
    monkeypatch.setattr(drawing_pictures, "who", lambda conn, doc, user=None: ("u1", "x"))
    monkeypatch.setattr(drawing_pictures, "not_eligible", lambda conn, doc: "a merged file read through its parts")
    assert S.read("d1") == "skipped:not eligible" and app["asked"] == 0
    monkeypatch.setattr(drawing_pictures, "not_eligible", lambda conn, doc: None)
    monkeypatch.setattr(claude_host, "ready", lambda feature, root=None: (False, "not connected"))
    assert S.read("d1").startswith("skipped:") and app["asked"] == 0 and S.enqueue("d1") is False


def test_the_consent_record_is_written_before_the_picture_goes(storage, app, monkeypatch):  # noqa: F811
    _doc("d1", PAGES)
    seen = {}

    def ask(doc, images, stopped):
        with db.connect() as conn:
            seen["records"] = conn.execute("SELECT document_id, why FROM picture_reading_consent").fetchall()
        return _says("no", []), "m"

    monkeypatch.setattr(S, "_ask", ask)
    S.read("d1")
    assert [tuple(r) for r in seen["records"]] == [("d1", "signature table reading")]


def test_a_new_file_hash_drops_the_signed_state_and_a_re_read_is_wanted(storage, app):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    assert _state("d1")[0] == "approved"
    with db.connect() as conn:
        conn.execute("UPDATE documents SET sha256 = ? WHERE id = 'd1'", ("f" * 64,))
        assert S.reading(conn, "d1") is None  # a reading of an older file is never served
        S.apply(conn, "d1")
    assert _state("d1") == ("reply_unsigned", None, None)
    assert S.read("d1") == "read" and _state("d1")[0] == "approved"  # read again for the new file


def test_a_text_re_read_keeps_a_current_ai_signature_and_a_changed_text_loses_it(storage, app):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    with db.connect() as conn:
        correspondence_store._upsert(conn, "d1", correspondence.recognise(NAME, PAGES), "pages")
    assert _state("d1")[0] == "approved"
    with db.connect() as conn:  # the form's text now reads as having no written reply: never signed
        correspondence_store._upsert(conn, "d1", correspondence.recognise(NAME, [HEAD + "company response\nwrite here\n"]), "pages")
    assert _state("d1")[0] == "unanswered"


def test_a_form_with_no_reply_section_or_a_word_form_is_unclear_without_asking(storage, app, monkeypatch):  # noqa: F811
    _doc("d1", PAGES)
    monkeypatch.setattr(unread, "_ref", lambda conn, doc: {"word": True, "path": None, "pages": 2})
    app["answer"] = _says("yes", [_row()])
    assert S.read("d1") == "read" and app["asked"] == 0 and _state("d1")[0] == "reply_unsigned"
    with db.connect() as conn:
        assert S.reading(conn, "d1")["label"] == S.LABEL


# ---- the way back, and the places that use the signed state

def test_switch_off_is_corr_5_alone(storage, app, monkeypatch):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    with db.connect() as conn:
        correspondence_store.ensure(conn)
        conn.execute("UPDATE correspondence_items SET recogniser_version = ?", (correspondence_store.RECOGNISER_VERSION,))
        assert tqc.approved_reply_ids(frozenset({"d1"}), conn) == ["d1"]
    monkeypatch.setattr(settings, "correspondence_signature_ai_enabled", False)
    with db.connect() as conn:
        assert tqc.approved_reply_ids(frozenset({"d1"}), conn) == []
        from app import evidence_authority as EA

        assert EA.classes_of(conn, ["d1"]) == {"d1": EA.CORRESPONDENCE}
    assert S.read("d1") == "skipped:switched off" and S.enqueue("d1") is False
    with db.connect() as conn:
        assert S.apply(conn, "d1") is None  # nothing is changed while the switch is off


def test_evidence_and_source_say_the_label_until_the_form_is_confirmed(storage, app):  # noqa: F811
    from app import evidence_authority as EA

    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    with db.connect() as conn:
        assert EA.classes_of(conn, ["d1"]) == {"d1": EA.COMPANY_APPROVED_AI}
        assert "to be checked" in EA.words(EA.COMPANY_APPROVED_AI)
        S.confirm(conn, "d1", "u1")
        assert EA.classes_of(conn, ["d1"]) == {"d1": EA.COMPANY_APPROVED}


def test_the_old_recogniser_filters_still_apply_to_an_ai_signed_row(storage, app):  # noqa: F811
    from app import correspondence_queue

    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    with db.connect() as conn:
        assert correspondence_queue._answered_elsewhere(conn, "d2", "PRJ-CTR-CMP-CFC-90042")
        conn.execute("UPDATE correspondence_items SET recogniser_version = 'corr-4'")
        assert not correspondence_queue._answered_elsewhere(conn, "d2", "PRJ-CTR-CMP-CFC-90042")
        assert tqc.approved_reply_ids(frozenset({"d1"}), conn) == []


def test_dated_before_rule_uses_the_checked_date(storage, app, monkeypatch):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    with db.connect() as conn:
        monkeypatch.setattr(settings, "search_holdout_policy", "operational")
        assert "d1" not in correspondence_store.not_dated_before_ids(conn, "2026-12-05")
        assert "d1" in correspondence_store.not_dated_before_ids(conn, "2026-11-30")


def test_logs_carry_no_document_text(storage, app, caplog):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = RuntimeError("invented break with jon doe")
    with caplog.at_level("INFO"):
        S.read("d1")
    assert "jon doe" not in caplog.text and "seal plan" not in caplog.text

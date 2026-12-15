"""A TQ / CFC form's signature table, read as a PICTURE by the connected Claude app (owner, 7 Dec 2026, AI-first). Code checks only that the
date the app reports is written in the reply section; the app's answers here are invented, no app and no network. Invented forms only."""

from __future__ import annotations

import json
import sqlite3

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


def _row(section="reply", party="COMPANY", name=True, date="30/11/2026", role="company rep.", basis="printed"):
    return {"section": section, "role": role, "party": party, "party_basis": basis, "name_present": name, "date": date}


def _says(decision, rows, reason="invented reason", decided="auto"):
    """The app's answer. `decided` defaults to the first row (the row the decision rests on); {} for none."""
    if decided == "auto":
        decided = rows[0] if rows and decision == "yes" else {}
    return {"company_signed": decision, "rows": rows, "decided_row": decided, "reason": reason}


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
    assert out["decision"] == "unclear" and "date it read is not found in the reply section" in out["reason"]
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


# ---- B1: a whole date, never a piece of one

def test_a_date_is_matched_as_a_whole_token_never_a_substring():
    sec = "company response\nname: jon doe\ndate: 21/11/2026\n"
    assert S.date_in_section("1/11/2026", sec) == []  # a piece of 21/11/2026
    assert S.date_in_section("21/11/2026", sec) != []
    assert S.date_in_section("1/11/26", "date: 21/11/265\n") == []  # a year of three figures is no date
    assert S.date_in_section("1/11/26", "date: 1/11/2026\n") != []  # two-figure year reads as 20xx
    assert S.date_in_section("30/11/2026", "x 30/11/2026. next 130/11/2026\n") != []  # a full stop after a date is not part of it
    assert S.date_in_section("30/11/2026", "ref 130/11/2026\n") == []
    assert S.date_in_section("30/11/2026", "ref 30/11/20261\n") == []


def test_day_first_and_month_first_are_never_mixed():
    assert S.date_in_section("03/04/2026", "date: 04/03/2026\n") == []  # 3 April vs 4 March: different under either reading
    assert S.date_in_section("03/04/2026", "date: 03/04/2026\n") != []
    assert S.date_in_section("30/11/2026", "date: 11/30/2026\n") != []  # only one reading is a real day on each side: the same date
    assert S.date_in_section("30 Nov 2026", "date: 30/11/2026\n") != []
    assert S.date_in_section("3 April 2026", "date: 04/03/2026\n") != []  # 04/03 can be 3 April month-first, and the other is a real date too
    assert S.date_in_section("4 March 2026", "date: 04/03/2026\n") != []
    assert S.date_in_section("5 March 2026", "date: 04/03/2026\n") == []


def test_judge_with_a_piece_of_a_longer_date_is_unclear():
    sec = "company response\nagreed\njon doe\n21/11/2026\n"
    out = S.judge(_says("yes", [_row(date="1/11/2026")]), sec)
    assert out["decision"] == "unclear" and "not found in the reply section" in out["reason"]
    assert S.judge(_says("yes", [_row(date="21/11/2026")]), sec)["decision"] == "yes"


def test_yes_without_a_decided_row_or_with_a_wrong_decided_row_is_unclear():
    text = correspondence.reply_section(PAGES)[2]
    assert S.judge(_says("yes", [_row()], decided={}), text)["decision"] == "unclear"
    assert S.judge(_says("yes", [_row()], decided=_row(party="contractor")), text)["decision"] == "unclear"
    assert S.judge(_says("yes", [_row()], decided=_row(section="query originator")), text)["decision"] == "unclear"
    out = S.judge(_says("yes", [_row(basis="inferred")]), text)
    assert out["decision"] == "yes" and "inferred" in out["reason"] and out["decided_row"]["party_basis"] == "inferred"


# ---- an unconfirmed reading changes NO state; only a confirmation does

def _count(conn, table):
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    except sqlite3.OperationalError:  # no such table in this stand-in database: nothing there
        return 0


def _snapshot(doc):
    """Every place a signed reply is read as raw state, in one tuple."""
    from app import correspondence_queue, correspondence_reopen
    from app.aim_review import contract_package

    with db.connect() as conn:
        counts = conn.execute("SELECT kind, state, queue_action, COUNT(*) FROM correspondence_items GROUP BY 1,2,3").fetchall()
        return {
            "state": _state(doc),
            "queue": conn.execute("SELECT queue_action, query_id FROM correspondence_items WHERE document_id=?", (doc,)).fetchone()[:],
            "queries": _count(conn, "technical_queries"),
            "counts": [tuple(r) for r in counts],
            "answered_elsewhere": correspondence_queue._answered_elsewhere(conn, "other", "PRJ-CTR-CMP-CFC-90042"),
            "offer": conn.execute(f"SELECT COUNT(*) {correspondence_reopen._OFFER}", (correspondence_store.RECOGNISER_VERSION,)).fetchone()[0],
            "clarification": contract_package._clarification(conn, doc, ["x"]),
            "dated_before": {
                d: doc in correspondence_store.not_dated_before_ids(conn, d) for d in ("2026-12-05", "2026-11-30", "2026-11-01")
            },
        }


def test_an_unconfirmed_yes_changes_no_state_no_queue_no_offer_no_clarification_no_benchmark(storage, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    _doc("d1", PAGES)
    _doc("d2", PAGES)  # the same number, held twice
    with db.connect() as conn:
        conn.execute("UPDATE correspondence_items SET recogniser_version = ?", (correspondence_store.RECOGNISER_VERSION,))
        conn.execute("UPDATE correspondence_items SET queue_action = 'answered_in_library' WHERE document_id = 'd1'")
        conn.execute("UPDATE correspondence_items SET queue_action = 'needs_person' WHERE document_id = 'd2'")
    before = _snapshot("d1")
    assert before["offer"] >= 1
    app["answer"] = _says("yes", [_row()])
    assert S.read("d2") == "read" and S.read("d1") == "read"
    with db.connect() as conn:
        assert S.reading(conn, "d2")["decision"] == "yes" and S.ai_yes_ids(conn, ["d1", "d2"]) == {"d1", "d2"}
    assert _snapshot("d1") == before and _state("d1") == ("reply_unsigned", None, None)
    # the same after a text re-read and a start-up sweep
    with db.connect() as conn:
        correspondence_store._upsert(conn, "d1", correspondence.recognise(NAME, PAGES), "pages")
    S.enqueue_pending()
    assert _snapshot("d1") == before


def test_with_the_switch_off_every_consumer_is_the_same_as_with_no_reading_at_all(storage, app, monkeypatch):  # noqa: F811
    from app import evidence_authority as EA

    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    _doc("d1", PAGES)
    with db.connect() as conn:
        conn.execute("UPDATE correspondence_items SET recogniser_version = ?", (correspondence_store.RECOGNISER_VERSION,))

    def everything():
        with db.connect() as conn:
            return (_snapshot("d1"), EA.classes_of(conn, ["d1"]), tqc.approved_reply_ids(frozenset({"d1"}), conn),
                    S.ai_yes_ids(conn), S.confirmed_ids(conn, ["d1"]))

    monkeypatch.setattr(settings, "correspondence_signature_ai_enabled", False)
    none_at_all = everything()
    monkeypatch.setattr(settings, "correspondence_signature_ai_enabled", True)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    assert everything() != none_at_all  # switched on, the labelled evidence consumers see the reading
    monkeypatch.setattr(settings, "correspondence_signature_ai_enabled", False)
    assert everything() == none_at_all
    assert S.read("d1") == "skipped:switched off" and S.enqueue("d1") is False
    with db.connect() as conn:
        assert S.apply(conn, "d1") is None and S.confirm(conn, "d1", "u1") is False


def test_evidence_and_source_say_the_label_while_the_form_stays_unsigned(storage, app):  # noqa: F811
    from app import evidence_authority as EA

    _doc("d1", PAGES)
    with db.connect() as conn:
        conn.execute("UPDATE correspondence_items SET recogniser_version = ?", (correspondence_store.RECOGNISER_VERSION,))
        assert EA.classes_of(conn, ["d1"]) == {"d1": EA.CORRESPONDENCE}
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    with db.connect() as conn:
        assert EA.classes_of(conn, ["d1"]) == {"d1": EA.COMPANY_APPROVED_AI}
        assert "to be checked" in EA.words(EA.COMPANY_APPROVED_AI)
        assert tqc.approved_reply_ids(frozenset({"d1"}), conn) == ["d1"]
        assert S.unconfirmed_ai_ids(conn, ["d1"]) == {"d1"}
    assert _state("d1")[0] == "reply_unsigned"


def test_a_confirmation_promotes_that_form_only_with_an_audit_event_and_the_queue_runs(storage, app, monkeypatch):  # noqa: F811
    from app import evidence_authority as EA

    _doc("d1", PAGES)
    _doc("d2", PAGES)
    with db.connect() as conn:
        conn.execute("UPDATE correspondence_items SET recogniser_version = ?", (correspondence_store.RECOGNISER_VERSION,))
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    S.read("d2")
    with db.connect() as conn:
        assert not S.confirm(conn, "nothing-read", "u1")
        assert S.confirm(conn, "d1", "u1")
        assert S.reading(conn, "d1")["label"] == S.CONFIRMED_LABEL and S.reading(conn, "d2")["label"] == S.LABEL
        assert S.confirmed_ids(conn, ["d1", "d2"]) == {"d1"}
        assert EA.classes_of(conn, ["d1", "d2"]) == {"d1": EA.COMPANY_APPROVED, "d2": EA.COMPANY_APPROVED_AI}
        event = conn.execute("SELECT action, resource_type, resource_id, actor_user_id FROM audit_events WHERE action='signature_reading_confirmed'").fetchall()
        assert [tuple(r) for r in event] == [("signature_reading_confirmed", "document", "d1", "u1")]
    assert _state("d1") == ("approved", S.CONFIRMED_BY, "2026-11-30") and _state("d2")[0] == "reply_unsigned"
    # a text re-read keeps the confirmed form signed; a changed file or text loses it
    with db.connect() as conn:
        correspondence_store._upsert(conn, "d1", correspondence.recognise(NAME, PAGES), "pages")
    assert _state("d1")[0] == "approved"
    with db.connect() as conn:
        correspondence_store._upsert(conn, "d1", correspondence.recognise(NAME, [HEAD + "company response\nwrite here\n"]), "pages")
    assert _state("d1")[0] == "unanswered"
    # the way back: a confirmed form is corr-5 again after the start-up sweep
    with db.connect() as conn:
        correspondence_store._upsert(conn, "d2", correspondence.recognise(NAME, PAGES), "pages")
        S.confirm(conn, "d2", "u1")
    assert _state("d2")[0] == "approved"
    monkeypatch.setattr(settings, "correspondence_signature_ai_enabled", False)
    with db.connect() as conn:
        assert S.demote_all(conn) == 1
    assert _state("d2") == ("reply_unsigned", None, None)


def test_a_new_file_hash_drops_a_confirmed_state_and_a_re_read_is_wanted(storage, app):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    with db.connect() as conn:
        S.confirm(conn, "d1", "u1")
    assert _state("d1")[0] == "approved"
    with db.connect() as conn:
        conn.execute("UPDATE documents SET sha256 = ? WHERE id = 'd1'", ("f" * 64,))
        assert S.reading(conn, "d1") is None  # a reading of an older file is never served
        S.apply(conn, "d1")
    assert _state("d1") == ("reply_unsigned", None, None)
    assert S.read("d1") == "read" and _state("d1")[0] == "reply_unsigned"  # read again for the new file; unconfirmed changes nothing


def test_the_stored_reading_keeps_all_rows_and_the_decided_row(storage, app):  # noqa: F811
    _doc("d1", PAGES)
    rows = [_row("query originator", "contractor", True, "03/11/26", role="contractor eng."), _row(basis="inferred")]
    app["answer"] = _says("yes", rows, decided=rows[1])
    S.read("d1")
    with db.connect() as conn:
        got = S.reading(conn, "d1")
    assert len(got["rows"]) == 2 and got["decided_row"]["party_basis"] == "inferred" and got["decision"] == "yes"


def test_a_blocked_file_is_never_asked_and_no_consent_record_is_written(storage, app, monkeypatch):  # noqa: F811
    from app import technical_query_material

    _doc("d1", PAGES)
    monkeypatch.setattr(technical_query_material, "_blocked", lambda conn, doc: True)
    app["answer"] = _says("yes", [_row()])
    assert S.read("d1") == "skipped:blocked" and app["asked"] == 0
    with db.connect() as conn:
        assert _count(conn, "picture_reading_consent") == 0


def test_a_word_form_marks_an_older_reading_superseded(storage, app, monkeypatch):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    with db.connect() as conn:
        conn.execute(f"UPDATE {S._TABLE} SET failed = 1")  # a failed reading is read again
    monkeypatch.setattr(unread, "_ref", lambda conn, doc: {"word": True, "path": None, "pages": 2})
    assert S.read("d1") == "read"
    with db.connect() as conn:
        got = S.reading(conn, "d1")
    assert got["decision"] == "unclear" and got["supersedes"] and "replaces" in got["supersedes"]


# ---- storing, failures, gates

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
    assert S.read("d2") == "read"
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


def test_a_form_with_no_reply_section_or_a_word_form_is_unclear_without_asking(storage, app, monkeypatch):  # noqa: F811
    _doc("d1", PAGES)
    monkeypatch.setattr(unread, "_ref", lambda conn, doc: {"word": True, "path": None, "pages": 2})
    app["answer"] = _says("yes", [_row()])
    assert S.read("d1") == "read" and app["asked"] == 0 and _state("d1")[0] == "reply_unsigned"
    with db.connect() as conn:
        assert S.reading(conn, "d1")["label"] == S.LABEL


def test_the_old_recogniser_filters_still_apply_to_a_confirmed_row(storage, app):  # noqa: F811
    from app import correspondence_queue

    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    with db.connect() as conn:
        assert not correspondence_queue._answered_elsewhere(conn, "d2", "PRJ-CTR-CMP-CFC-90042")  # unconfirmed: not answered
        S.confirm(conn, "d1", "u1")
        assert correspondence_queue._answered_elsewhere(conn, "d2", "PRJ-CTR-CMP-CFC-90042")
        conn.execute("UPDATE correspondence_items SET recogniser_version = 'corr-4'")
        assert not correspondence_queue._answered_elsewhere(conn, "d2", "PRJ-CTR-CMP-CFC-90042")
        assert tqc.approved_reply_ids(frozenset({"d1"}), conn) == []


def test_dated_before_rule_uses_the_checked_date_after_confirmation_only(storage, app, monkeypatch):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = _says("yes", [_row()])
    S.read("d1")
    monkeypatch.setattr(settings, "search_holdout_policy", "operational")
    with db.connect() as conn:
        assert "d1" in correspondence_store.not_dated_before_ids(conn, "2026-12-05")  # unconfirmed: a written reply, always out
        S.confirm(conn, "d1", "u1")
        assert "d1" not in correspondence_store.not_dated_before_ids(conn, "2026-12-05")
        assert "d1" in correspondence_store.not_dated_before_ids(conn, "2026-11-30")


def test_logs_carry_no_document_text(storage, app, caplog):  # noqa: F811
    _doc("d1", PAGES)
    app["answer"] = RuntimeError("invented break with jon doe")
    with caplog.at_level("INFO"):
        S.read("d1")
    assert "jon doe" not in caplog.text and "seal plan" not in caplog.text


def test_company_roles_come_from_a_local_file_and_reach_the_prompt_only_when_listed(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    assert S.company_roles() == [] and S.prompt_system() == S.SYSTEM  # no file: empty default
    (tmp_path / S.ROLES_FILE).write_text("not json")
    assert S.company_roles() == [] and S.prompt_system() == S.SYSTEM
    (tmp_path / S.ROLES_FILE).write_text(json.dumps(["invented role alpha", " ", "invented role beta"]))
    assert S.company_roles() == ["invented role alpha", "invented role beta"]
    assert "Roles known to be COMPANY's" in S.prompt_system() and "invented role beta" in S.prompt_system()
    text = correspondence.reply_section(PAGES)[2]
    out = S.judge(_says("yes", [_row(role="invented role alpha", basis=S.ROLE_BASIS)]), text)
    assert out["decision"] == "yes" and out["decided_row"]["party_basis"] == S.ROLE_BASIS.casefold() and "role an admin listed" in out["reason"]

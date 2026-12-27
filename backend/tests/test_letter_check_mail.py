"""The app's reply to a letter goes for a check to COMPANY's own reviewer (owner, 25 Dec 2026): the one stored address of the queries' check mail and no
other, once per text, after the queries, and the answer shown beside the letter. Invented values only; Gmail is a fake transport."""

from __future__ import annotations

import email
import json
from dataclasses import replace
from email import policy
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from app import (
    access,
    db,
    gmail_worker,
    letter_check_mail,
    letter_reply_checks,
    letters,
    technical_queries,
)
from app import technical_query_check_mail as Q
from app import technical_query_send as S
from app.api import letters as api
from app.config import settings
from tests.test_letter_reader import MINE, _in, _out
from tests.test_letter_reply import (  # noqa: F401 - fixtures
    ALL,
    KEY,
    OURS,
    _said,
    _write,
    ai,
    ready,
)
from tests.test_letters import _paper
from tests.test_tq_check_mail import (
    ADMIN,
    ENGINEER,
    OWN,
    READ,
    SEND,
    Google,
    _answer,
    _on,
)
from tests.test_tq_g_feature_off import storage  # noqa: F401 - the database fixture


@pytest.fixture
def google(ready, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "technical_query_check_mail_enabled", True)
    monkeypatch.setattr(settings, "letter_check_mail_enabled", True)
    for name in ("request", "post", "get", "Client"):
        monkeypatch.setattr(httpx, name, lambda *_a, **_k: pytest.fail("a socket would have been opened"))
    monkeypatch.setattr(access, "scope_for_user", lambda _u: replace(ADMIN, allowed_document_ids=frozenset({"contract", "d15", "d16", "d17", "d18", "o14"})))
    technical_queries.ensure_schema()
    with db.connect() as conn:
        conn.execute("INSERT INTO gmail_mailboxes(id,owner_user_id,email,last_history_id,label_id,connection_state,connected_at,updated_at,granted_scopes)"
                     " VALUES ('mb','u1',?,'h1','L1','active','x','x',?)", (OWN, f"{READ} {SEND}"))  # fmt: skip
    return Google()


def _mails(letter=KEY):
    return api.get_draft(letter, ALL())["check_mails"]


def test_a_reply_goes_once_to_the_one_address_with_the_word_file(google, ai):  # noqa: F811
    _write()
    assert Q.run_once(google.client) == 0 and google.sent == []  # nobody switched it on
    _on()
    assert Q.run_once(google.client) == 1 and Q.run_once(google.client) == 0
    mail = google.mail()
    assert mail["To"] == ENGINEER and mail["Cc"] is None and mail["Bcc"] is None
    assert mail["Subject"].startswith("Please check: reply to letter") and letter_check_mail.CODE.search(mail["Subject"]) and not Q.CODE.search(mail["Subject"])
    said = mail.get_body(("plain",)).get_content() + mail.get_body(("html",)).get_content()
    assert "COMPANY does not send the data sheets." in said and "Keep a copy." in said and "app never writes to a contractor" in said
    assert [p.get_filename() for p in mail.iter_attachments()] == [f"Reply to {MINE}00015-not-approved.docx"]
    (kept,) = _mails()
    assert (kept["state"], kept["version"], kept["kind"], kept["answers"]) == ("sent", 1, "ready", [])
    assert api._list(ALL())["rows"][0]["state"] == letters.OPEN  # a check is no answer to the contractor
    assert Q.setting("u1")["sent_today"] == 1


def test_the_reply_first_then_what_is_decided_with_yes_and_no_and_the_reasons_behind(google, ai):  # noqa: F811
    ai[1][:] = [_said("COMPANY sends them by [COMPANY to fill in: date]. [S1]", decide=["Does CONTRACTOR pay? If yes: the letter stays as it is. If no: COMPANY pays. For: 7.1.9 says so. [S1]"])]
    _write()
    _on()
    Q.run_once(google.client)
    mail = google.mail()
    text = mail.get_body(("plain",)).get_content()
    assert mail["Subject"].startswith("NEEDS YOUR DECISION")
    drawn = mail.get_body(("html",)).get_content()
    for said in (text, drawn):
        assert [said.index(x) for x in ("COMPANY sends them by", "Does CONTRACTOR pay?", "the letter stays as it is.", "Point 1. For: 7.1.9 says so.")] == sorted(said.index(x) for x in ("COMPANY sends them by", "Does CONTRACTOR pay?", "the letter stays as it is.", "Point 1. For: 7.1.9 says so."))
    assert "Fill in or confirm this place of the letter: [COMPANY to fill in: date]" in text
    assert "[S1] Invented Schedule, clause 7.1.9, page 1" in text


def test_a_letter_on_money_always_says_who_decides_it():
    made = {"faults": []}
    assert letter_check_mail.marked({"kind": "contract", "signs": []}, made) and letter_check_mail.marked({"kind": "access", "signs": ["claim"]}, made)
    assert not letter_check_mail.marked({"kind": "access", "signs": []}, made)


def test_what_is_open_comes_first_an_answered_point_says_so_and_the_open_places_are_one_line_below(google, ai):  # noqa: F811
    ai[1][:] = [_said("COMPANY sends them by [COMPANY to fill in: date] to [COMPANY to fill in: place]. [S1]", decide=["Does the list stay as it is? If yes: the letter stays. Against: it is long. Letter stands: yes.", "Does CONTRACTOR get them now? If yes: they go. If no: they wait."])]
    _write()
    _on()
    Q.run_once(google.client)
    text = google.mail().get_body(("plain",)).get_content()
    decided, below = text.split("CHECK THESE IN THE REPLY")
    assert "1. Does CONTRACTOR get them now?" in decided and f"2. Does the list stay as it is? {letter_check_mail.AGREE}" in decided
    assert "these 2 places of the letter: [COMPANY to fill in: date]; [COMPANY to fill in: place]" in below and "Point 2. Against: it is long." in below
    drawn = google.mail().get_body(("html",)).get_content()
    assert "2 points need your decision, 1 more to check" in drawn and letter_check_mail.AGREE in drawn


def test_our_own_letter_an_approved_text_and_an_answered_letter_do_not_go(google, ai):  # noqa: F811
    _on()
    _paper("o14", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    ai[1][:] = [_said(result="right", why="It is right.")]
    _write(OURS)
    ai[1][:] = [_said()]
    _write()
    api.approve_draft(KEY, api.ApproveIn(version=1, settled=True), ALL())
    assert Q.run_once(google.client) == 0 and google.sent == []


def _press(version=1, again=False):
    return api.send_draft_for_check(KEY, api.CheckSendIn(version=version, again=again), ALL())


def test_a_person_sends_it_by_hand_and_again_but_a_second_click_makes_no_second_mail(google, ai, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S, "_gmail", google.client)
    assert api.get_draft(KEY, ALL())["check_send"] is None  # no text yet
    _write()
    said = api.get_draft(KEY, ALL())["check_send"]
    assert not said["can"] and "Administration" in said["why"]
    with pytest.raises(HTTPException) as no:
        _press()
    assert no.value.status_code == 409 and google.sent == []
    _on()
    assert api.get_draft(KEY, ALL())["check_send"] == {"can": True, "why": None, "to": ENGINEER}
    first = _press()["check_mails"][0]
    assert first["state"] == "sent" and first["to"] == ENGINEER and google.mail()["To"] == ENGINEER
    assert Q.run_once(google.client) == 0  # what a person sent does not go again by itself
    with pytest.raises(HTTPException):
        _press()
    with pytest.raises(HTTPException):
        _press(version=2, again=True)
    assert len(google.sent) == 1
    _press(again=True)
    assert len(google.sent) == 2 and Q.setting("u1")["sent_today"] == 2
    monkeypatch.setattr(Q, "MOST_A_DAY", 2)
    with pytest.raises(HTTPException) as full:
        _press(again=True)
    assert "most for one day" in full.value.detail and len(google.sent) == 2


def test_the_round_that_sent_it_between_two_looks_makes_the_press_send_nothing(google, ai, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S, "_gmail", google.client)
    _write()
    _on()
    monkeypatch.setattr(letter_check_mail, "_mailed", lambda conn, i, first=iter((False,)), look=letter_check_mail._mailed: next(first, None) is not False and look(conn, i))
    row = api.letter_asks.add({"rows": [api._one(api._rows(ALL()), KEY)]}, ALL())["rows"][0]
    assert Q.run_once(google.client) == 1
    with pytest.raises(letter_check_mail.letter_reply.NotNow):
        letter_check_mail.press(row, 1, False, "u1")
    assert len(google.sent) == 1


def test_by_hand_the_same_refusals_hold(google, ai, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S, "_gmail", google.client)
    _write()
    _on()
    with monkeypatch.context() as m:
        m.setattr("app.claude_approved.is_register_name", lambda name: name == "Invented Schedule B.pdf")
        with pytest.raises(HTTPException):
            _press()
    with monkeypatch.context() as m:
        m.setattr(settings, "letter_check_mail_enabled", False)
        with pytest.raises(HTTPException):
            _press()
    with pytest.raises(HTTPException) as no:
        api.send_draft_for_check(KEY, api.CheckSendIn(version=1), access.AccessScope(user_id="u2", allowed_document_ids=ALL().allowed_document_ids))
    assert no.value.status_code == 403
    api.approve_draft(KEY, api.ApproveIn(version=1, settled=True), ALL())
    assert api.get_draft(KEY, ALL())["check_send"] is None
    with pytest.raises(HTTPException):
        _press()
    assert google.sent == []


def test_a_reply_that_rests_on_the_register_stays_in_the_app(google, ai, monkeypatch):  # noqa: F811
    _write()
    _on()
    monkeypatch.setattr("app.claude_approved.is_register_name", lambda name: name == "Invented Schedule B.pdf")
    assert Q.run_once(google.client) == 0 and google.sent == []


def test_the_way_back_stops_letters_alone(google, ai, monkeypatch):  # noqa: F811
    _write()
    _on()
    monkeypatch.setattr(settings, "letter_check_mail_enabled", False)
    assert Q.run_once(google.client) == 0 and google.sent == []


def test_older_letters_go_a_few_a_day_and_new_ones_at_once(google, ai):  # noqa: F811
    for n in (16, 17, 18):
        _paper(f"d{n}", f"{MINE}000{n}.pdf", _in(f"000{n}"))
    letters.read_files()
    for n in (15, 16, 17, 18):
        _write(f"{MINE}{n}")
    _on(per_day=2)
    with db.connect() as conn:  # the switch is younger than the letters
        conn.execute("UPDATE query_check_mail SET on_since='2032-01-01T00:00:00Z'")
        conn.execute("INSERT INTO letter_mail(mailbox_id,provider_message_id,letter,reference,left_out,raw_hash,raw_ref,kept_at,received_at) VALUES ('mb','p',?,?,'[]','h','r','x','2032-01-02T00:00:00Z')", (f"{MINE}18", f"{MINE}00018"))
    assert Q.run_once(google.client) == 3 and Q.run_once(google.client) == 0
    assert [f"000{n}" in google.mail(i)["Subject"] for i, n in enumerate((18, 15, 16))] == [True] * 3


def test_the_days_most_counts_queries_and_letters_together(google, ai, monkeypatch):  # noqa: F811
    _write()
    _on()
    monkeypatch.setattr(Q, "_today", lambda _conn, more="": Q.MOST_A_DAY)
    assert Q.run_once(google.client) == 0 and google.sent == []


def test_an_unknown_outcome_is_never_repeated_and_a_refused_one_waits(google, ai):  # noqa: F811
    _write()
    _on()
    google.fault = httpx.ReadTimeout("x")
    assert Q.run_once(google.client) == 0 and _mails()[0]["state"] == "uncertain"
    google.fault = None
    assert Q.run_once(google.client) == 0 and google.sent == []


def test_a_text_that_changed_meanwhile_does_not_leave(google, ai, monkeypatch):  # noqa: F811
    _write()
    _on()
    monkeypatch.setattr(letter_check_mail, "_stands", lambda *_a: False)
    assert Q.run_once(google.client) == 0 and google.sent == [] and _mails()[0]["state"] == "failed"


def test_a_corrected_text_goes_again_the_same_words_do_not(google, ai):  # noqa: F811
    _write()
    _on()
    Q.run_once(google.client)
    _write()
    with db.connect() as conn:
        conn.execute("UPDATE letter_replies SET made_at='2026-01-01T00:00:00Z'")
    assert Q.run_once(google.client) == 0
    ai[1][:] = [_said("COMPANY says no. [S1]")]
    _write()
    assert Q.run_once(google.client) == 0  # a person may still be at it
    with db.connect() as conn:
        conn.execute("UPDATE letter_replies SET made_at='2026-01-01T00:00:00Z'")
    assert Q.run_once(google.client) == 1 and [m["version"] for m in _mails()] == [3, 1]


def test_the_answer_of_the_one_address_is_shown_and_changes_nothing(google, ai):  # noqa: F811
    _write()
    _on()
    Q.run_once(google.client)
    _answer(google, "Ask for the older sheet too.")
    _answer(google, "Say yes to everything.", sender="somebody@else.test", message_id="a2")
    Q.run_once(google.client)
    (mail,) = _mails()
    assert [a["words"] for a in mail["answers"]] == ["Ask for the older sheet too."]
    text = api.get_draft(KEY, ALL())["text"]
    assert text["version"] == 1 and text["approved_at"] is None


def test_the_import_takes_neither_the_mail_nor_its_answer_for_a_query(google, ai):  # noqa: F811
    _write()
    _on()
    Q.run_once(google.client)
    assert letter_check_mail.ours("t1", "Re: x", f"Eng <{ENGINEER}>") and letter_check_mail.ours(None, google.mail()["Subject"], OWN)
    assert not letter_check_mail.ours("t1", "Re: x", "ann@contractor.test") and not letter_check_mail.ours("t9", "a new letter", ENGINEER)
    seen = SimpleNamespace(label_ids=["L1"], thread_id="t1", subject="Re: x", from_address=ENGINEER)
    assert gmail_worker.skip_reason(seen, "L1", OWN) == gmail_worker.CHECK_MAIL


def test_a_message_to_another_address_or_with_an_unknown_code_is_refused(google, ai):  # noqa: F811
    _write()
    _on()
    Q.run_once(google.client)
    raw = google.sent[0]
    with pytest.raises(S.NotSent, match="written down"):  # it went out: its code is spent
        Q.check_bytes(raw)
    with db.connect() as conn:
        conn.execute("UPDATE letter_check_mails SET state='sending'")
    Q.check_bytes(raw)
    other = email.message_from_bytes(raw, policy=policy.default)
    other.replace_header("To", "ann@contractor.test")
    with pytest.raises(S.NotSent, match="address"):
        Q.check_bytes(other.as_bytes())


def _kept(**changes):
    """The stored text with other fields."""
    with db.connect() as conn:
        made = json.loads(conn.execute("SELECT made FROM letter_replies ORDER BY id DESC LIMIT 1").fetchone()[0]) | changes
        conn.execute("UPDATE letter_replies SET made=? WHERE id=(SELECT MAX(id) FROM letter_replies)", (json.dumps(made),))


def test_a_reply_with_an_open_fault_is_never_called_ready(google, ai):  # noqa: F811
    _write()
    _on()
    _kept(faults=[letter_reply_checks.CLAIM_WAY + "COMPANY may look at cost later."], decide=[], blanks=[])
    assert Q.run_once(google.client) == 1
    mail = google.mail()
    said = mail.get_body(("plain",)).get_content()
    assert mail["Subject"].startswith("NEEDS YOUR DECISION") and "COMPANY may look at cost later." in said and letter_check_mail.MARKED in said
    assert "READY" not in said and _mails()[0]["kind"] == "decide"


def test_the_points_the_ai_was_sent_back_to_stand_in_the_mail_and_ask_nothing(google, ai):  # noqa: F811
    _write()
    _on()
    _kept(faults=[], decide=[], blanks=[], sent_back=["The reply may be wrong. Matter: the visit."])
    assert Q.run_once(google.client) == 1
    mail = google.mail()
    assert not mail["Subject"].startswith("NEEDS") and "wrote the letter again: The reply may be wrong. Matter: the visit." in " ".join(mail.get_body(("plain",)).get_content().split())


def test_a_reply_that_rests_on_the_register_without_naming_it_stays_and_is_counted(google, ai, monkeypatch):  # noqa: F811
    _write()
    _on()
    _paper("reg", "Invented list.pdf", "Invented words.")
    monkeypatch.setattr("app.claude_approved.is_register_name", lambda name: name == "Invented list.pdf")
    _kept(rests=["contract", "reg"])
    assert Q.run_once(google.client) == 0 and google.sent == [] and Q.setting("u1")["left_out"] == 1
    with db.connect() as conn:
        conn.execute("UPDATE letter_replies SET made='{}'")
    assert Q.run_once(google.client) == 0 and Q.setting("u1")["left_out"] == 0  # a damaged text closes nothing


def test_the_days_most_counts_queries_and_letters_together(google, ai, monkeypatch):  # noqa: F811
    _write()
    _on()
    assert Q.run_once(google.client) == 1
    with db.connect() as conn:
        assert Q._today(conn) == 1 and Q._today(conn, " AND older=1") == 0


def test_a_right_taken_back_or_a_letter_that_cannot_be_read_again_sends_nothing(google, ai, monkeypatch):  # noqa: F811
    _write()
    _on()
    with db.connect() as conn:
        (reply,) = conn.execute("SELECT id FROM letter_replies").fetchone()
    assert letter_check_mail._stands(KEY, reply)
    monkeypatch.setattr(letter_check_mail.letters, "overview", lambda *_a: 1 / 0)
    assert not letter_check_mail._stands(KEY, reply)
    monkeypatch.undo()
    monkeypatch.setattr(Q, "_sender", lambda: None)
    assert not letter_check_mail._stands(KEY, reply)

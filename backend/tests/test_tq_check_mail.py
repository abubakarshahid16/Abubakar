"""A finished query reply goes by itself to COMPANY's own engineer (owner, 25 Dec 2026): one stored address and no other, once per version, nothing before an
administrator switched it on, open points said on top, and the engineer's answer shown beside the reply without changing it.
Invented values only; Gmail is a fake transport, no socket is opened."""

from __future__ import annotations

import base64
import email
import email.message
import json
import logging
from datetime import UTC, datetime
from email import policy

import httpx
import pytest
from fastapi import HTTPException

from app import access, db, gmail_auth, gmail_worker, technical_queries
from app import technical_query_check_mail as M
from app import technical_query_hold, technical_query_position
from app.api import technical_queries as api
from app.config import settings
from app.gmail_client import GmailApiClient, GmailMessage

from .test_technical_queries import temp_storage  # noqa: F401 - the fixture is used by name
from .test_tq_return_document import FORM_A, docx
from .test_tq_return_document_routes import _seed

pytestmark = pytest.mark.usefixtures("temp_storage")
OWN, ENGINEER = "tq.desk@example.com", "invented.engineer@gmail.com"
READ, SEND = gmail_auth.SCOPES[0], gmail_auth.SEND_SCOPE
ADMIN = access.AccessScope("u1", frozenset(), unrestricted=True, capabilities=frozenset({"admin"}))
GOOD = "mx.google.com; dkim=pass header.i=@gmail.com; spf=pass smtp.mailfrom=x@gmail.com; dmarc=pass (p=NONE) header.from=gmail.com"


class Google:
    """A fake Gmail that keeps what was sent and plays the conversation back."""

    def __init__(self):
        self.address, self.fault, self.sent, self.answers, self.gone, self.away = OWN, None, [], {}, set(), False

    def __call__(self, method, url, **kwargs):
        request = httpx.Request(method, url)
        path = url.split("/users/me", 1)[1]
        if self.away:
            raise httpx.ConnectError("x")
        if path == "/profile":
            return httpx.Response(200, json={"emailAddress": self.address}, request=request)
        if path == "/messages/send":
            if isinstance(self.fault, Exception):
                raise self.fault
            if self.fault:
                return httpx.Response(self.fault, json={}, request=request)
            self.sent.append(base64.urlsafe_b64decode(kwargs["json"]["raw"]))
            n = len(self.sent)
            return httpx.Response(200, json={"id": f"s{n}", "threadId": f"t{n}"}, request=request)
        if path.startswith("/threads/"):
            thread = path.rpartition("/")[2]
            if thread in self.gone:
                return httpx.Response(404, json={}, request=request)
            return httpx.Response(200, json={"messages": [{"id": f"s{thread[1:]}"}, *({"id": i} for i in self.answers.get(thread, {}))]}, request=request)
        found = next(a[path.rpartition("/")[2]] for a in self.answers.values() if path.rpartition("/")[2] in a)
        return httpx.Response(200, json={"raw": base64.urlsafe_b64encode(found).decode()}, request=request)

    def client(self, _mailbox):
        return GmailApiClient("invented-token", transport=self)

    def mail(self, n=-1):
        return email.message_from_bytes(self.sent[n], policy=policy.default)


@pytest.fixture
def google(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    monkeypatch.setattr(settings, "technical_query_check_mail_enabled", True)
    for name in ("request", "post", "get", "Client"):
        monkeypatch.setattr(httpx, name, lambda *_a, **_k: pytest.fail("a socket would have been opened"))
    monkeypatch.setattr(access, "scope_for_user", lambda _u: ADMIN)
    _seed(tmp_path, status="awaiting_review", form=docx(FORM_A), filename="QN-0903 form.docx", subject="TQ-0903 pump seal plan", sender="Ann <ann@contractor.test>")
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET ref_type='TQ'")
        conn.execute("INSERT INTO gmail_mailboxes(id,owner_user_id,email,last_history_id,label_id,connection_state,connected_at,updated_at,granted_scopes)"
                     " VALUES ('mb','u1',?,'h1','L1','active','x','x',?)", (OWN, f"{READ} {SEND}"))  # fmt: skip
    return Google()


def _on(address=ENGINEER, per_day=5):
    return api.put_check_mail(api.CheckMailIn(address=address, own_engineer=True, on=True, per_day=per_day), ADMIN)


def _more(tmp_path, *names, created="2026-12-01T00:00:00Z"):
    for name in names:
        _seed(tmp_path, status="awaiting_review", form=docx(FORM_A), filename=f"QN-{name}.docx", subject=f"TQ-{name} an invented question", query_id=name)
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET created_at=?, ref_type='CFC' WHERE id=?", (created, name))
            conn.execute("UPDATE query_drafts SET answer=answer || ? WHERE query_id=?", (f"\nItem {name}.", name))


def _answer(google, text, *, sender=ENGINEER, results=GOOD, thread="t1", message_id="a1", extra="", kind="plain"):
    google.answers.setdefault(thread, {})[message_id] = (
        f"Authentication-Results: {results}\r\nFrom: Eng <{sender}>\r\nTo: {OWN}\r\nSubject: Re: x\r\n{extra}Content-Type: text/{kind}; charset=utf-8\r\n\r\n{text}").encode()  # fmt: skip


def _shown():
    with db.connect() as conn:
        return M.shown(conn, "q1")


def test_nothing_goes_out_before_an_administrator_switched_it_on(google):
    assert M.run_once(google.client) == 0 and google.sent == []
    api.put_check_mail(api.CheckMailIn(address=ENGINEER, own_engineer=True, on=False), ADMIN)
    assert M.run_once(google.client) == 0 and google.sent == []


def test_a_finished_reply_goes_once_to_the_one_address_with_the_form(google):
    now = _on()
    assert now["on"] and now["problem"] is None and M.run_once(google.client) == 1
    mail = google.mail()
    assert mail["To"] == ENGINEER and mail["Cc"] is None and mail["Bcc"] is None and mail["From"] is None
    files = list(mail.iter_attachments())
    assert len(files) == 1 and files[0].get_filename().endswith("-DRAFT.docx")
    text = mail.get_body(("plain",)).get_content()
    assert "COMPANY accepts the proposed seal flush plan 53B" in text and "THE QUESTION" in text and "ann@contractor.test" not in text
    assert M.run_once(google.client) == 0 and len(google.sent) == 1  # once per version
    with db.connect() as conn:
        assert conn.execute("SELECT status FROM technical_queries").fetchone()[0] == "awaiting_review"
        new_version = "INSERT INTO query_drafts(id,query_id,version,answer,citations_json,created_at) SELECT ?,query_id,?,replace(answer,?,?),citations_json,? FROM query_drafts WHERE version=1"
        conn.execute(new_version, ("d2", 2, " (to be checked)", "", "2026-12-01T00:00:00Z"))
    M.run_once(google.client)
    marks = len(google.sent)
    with db.connect() as conn:
        conn.execute(new_version, ("d3", 3, "accepts", "does not accept", technical_queries.now()))
    assert M.run_once(google.client) == 0  # a moment old: a person may still be ticking its sentences
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET created_at='2026-12-01T00:00:00Z'")
    assert M.run_once(google.client) == 1 and len(google.sent) == marks + 1 and "THE REPLY (VERSION 3)" in google.mail().get_body(("plain",)).get_content()


def _approve(notes="**Notes for the engineer (not sent)**\n- An invented inside note."):
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved'")
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,comment,created_at) VALUES ('dec','q1','d-q1',NULL,'approve',NULL,'2026-12-02T00:00:00Z')")
        conn.execute("UPDATE query_drafts SET answer=answer || char(10) || ?", (notes,))


def _send_on(google):
    return M.send("q1", pressed_by="u1", draft_id="d-q1", client_for=google.client, passes_on=True)


def test_an_approved_reply_goes_only_by_a_press_once_to_the_one_address_and_carries_no_inside_note(google, monkeypatch):
    _on()
    assert M.run_once(google.client) == 1  # the check of the same reply, before the approval
    _approve()
    assert M.run_once(google.client) == 0 and len(google.sent) == 1  # never by itself
    item = api.get_technical_query("q1", ADMIN)
    assert item["status"] == "approved" and item["check_send"]["can"], item["check_send"]
    assert _send_on(google) == M.SENT and len(google.sent) == 2
    mail = google.mail()
    assert mail["To"] == ENGINEER and mail["Cc"] is None and mail["Bcc"] is None and mail["Subject"].startswith("Approved, for you to send: reply to")
    text, page = (mail.get_body((kind,)).get_content() for kind in ("plain", "html"))
    for said in (text, page):
        assert "COMPANY accepts the proposed seal flush plan 53B" in said and "invented inside note" not in said and "THE QUESTION" not in said
    assert M.APPROVED_HEAD in text and M.ASK_FIRST in text and M.OWN_TEXT not in text and len(list(mail.iter_attachments())) == 1
    item = api.get_technical_query("q1", ADMIN)
    assert not item["check_send"]["can"] and "once only" in item["check_send"]["why"]
    assert [m["passed_on"] for m in item["check_mails"]] == [True, False]
    assert _send_on(google) == "" and len(google.sent) == 2


def test_an_approved_reply_whose_form_holds_companys_own_text_says_so(google, monkeypatch):
    from app import technical_query_records

    _approve()
    monkeypatch.setattr(technical_query_records, "for_email", lambda _row: {"state": technical_query_records.COMPANY_TEXT})
    item, made = M.made_for("q1", ADMIN)
    mail = email.message_from_bytes(M.compose(item, made, to=ENGINEER, code="0123456789")[0], policy=policy.default)
    assert M.OWN_TEXT in mail.get_body(("plain",)).get_content()
    assert M.preview(item, made)["subject"].startswith("Approved, for you to send")


def test_an_approved_reply_on_hold_says_so_without_the_reason_and_an_answer_to_it_is_read_alone(google, monkeypatch):
    from app import technical_query_records, technical_query_unfinished

    _on()
    _approve()
    with db.connect() as conn:
        technical_query_hold.put(conn, api.get_technical_query("q1", ADMIN), "an invented inside reason", None)
    monkeypatch.setattr(technical_query_records, "for_email", lambda _row: {"state": technical_query_records.UNREADABLE})
    monkeypatch.setattr(technical_query_unfinished, "stored", lambda _draft: True)  # approved all the same: it goes
    assert api.get_technical_query("q1", ADMIN)["check_send"]["can"]
    assert _send_on(google) == M.SENT
    mail = google.mail()
    text, page = (mail.get_body((kind,)).get_content() for kind in ("plain", "html"))
    assert mail["Subject"].startswith("Approved, but on hold: reply to")
    for said in (text, page):
        assert f"1. {M.ON_HOLD}" in said and f"2. {M.RECORD_UNREAD}" in said and "invented inside reason" not in said and M.ON_RECORD not in said
    back = email.message.EmailMessage()
    back.set_content("Done.\n\n" + text)
    assert M.own_words(back) == "Done."


def test_a_press_on_an_approved_reply_never_ends_as_the_check_mail_with_its_notes(google):
    _on()
    assert _send_on(google) == "" and google.sent == []  # its approval was taken back meanwhile
    _approve()
    assert M.send("q1", pressed_by="u1", draft_id="d-q1", client_for=google.client) == "" and google.sent == []  # and the other way round


def test_a_press_on_a_page_that_showed_another_state_sends_nothing(google, monkeypatch):
    from app import technical_query_send

    _on()
    monkeypatch.setattr(technical_query_send, "_gmail", google.client)
    with pytest.raises(HTTPException) as back:
        _press("d-q1", approved=True)  # the page still showed the approval that was taken back
    _approve()
    with pytest.raises(HTTPException) as given:
        _press("d-q1")  # approved since the page was opened
    assert (back.value.status_code, given.value.status_code) == (409, 409) and google.sent == []
    assert _press("d-q1", approved=True)["check_mails"][0]["passed_on"] and len(google.sent) == 1


def test_a_failed_press_on_an_approved_reply_is_written_down_as_that(google, monkeypatch):
    _on()
    assert M.run_once(google.client) == 1  # the check before the approval
    _approve()
    with monkeypatch.context() as only:
        only.setattr(M, "compose", lambda *a, **k: 1 / 0)
        assert _send_on(google) == M.FAILED
    assert [(m["passed_on"], m["state"]) for m in _shown()] == [(True, "failed"), (False, "sent")]
    assert _send_on(google) == M.SENT  # it can be pressed again


def test_a_new_approved_letter_names_the_approved_one_it_replaces(google):
    _on()
    _approve()
    assert _send_on(google) == M.SENT
    with db.connect() as conn:
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,citations_json,created_at) SELECT 'd2',query_id,2,replace(answer,'accepts','does not accept'),citations_json,'2026-12-03T00:00:00Z' FROM query_drafts WHERE version=1")
        conn.execute("INSERT INTO query_decisions(id,query_id,draft_id,actor_user_id,decision,comment,created_at) VALUES ('dec2','q1','d2',NULL,'approve',NULL,'2026-12-04T00:00:00Z')")
    assert M.send("q1", pressed_by="u1", draft_id="d2", client_for=google.client, passes_on=True) == M.SENT
    assert f"1. {M.REPLACES.format(version=1)}" in google.mail().get_body(("plain",)).get_content()


def test_an_approval_taken_back_during_the_send_stops_it(google, monkeypatch):
    _on()
    _approve()
    real = M.check_bytes

    def taken_back(raw):
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET status='awaiting_review'")
        return real(raw)

    monkeypatch.setattr(M, "check_bytes", taken_back)
    assert _send_on(google) == M.FAILED and google.sent == []


def test_an_open_point_is_said_on_top_and_never_looks_finished(google, monkeypatch):
    _on()  # the seeded reply holds a sentence with a mark the app does not know: only a person can settle it
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET answer=answer || char(10) || ?", ("**Notes for the engineer (not sent)**\n- Decide first: which revision stands.",))
    assert M.run_once(google.client) == 1
    mail = google.mail()
    text = mail.get_body(("plain",)).get_content()
    assert mail["Subject"].startswith("NEEDS YOUR DECISION") and "NEEDS YOUR DECISION" in text and text.index("DECIDE THESE POINTS") < text.index("THE REPLY")
    assert "Decide first: which revision stands." in text[: text.index("THE QUESTION")]
    assert "Write OK" not in text and "clause 6.4" in text[: text.index("THE QUESTION")]
    with db.connect() as conn:  # a sentence a person can check, and nothing to decide
        conn.execute("UPDATE query_drafts SET answer=?, model='claude-x'", ("COMPANY accepts the proposed seal flush plan 53B [S1].\nThe Contract Price does not change.",))
    raw, kind = M.compose(*M.made_for("q1", ADMIN), to=ENGINEER, code="0123456789")
    mail = email.message_from_bytes(raw, policy=policy.default)
    page = mail.get_body(("html",)).get_content()
    assert kind == M.READY and mail["Subject"].startswith("Please check") and "Ready for your check" in page and "Write OK" in page
    assert "Check these in the reply" in page and "cost or time" in page and "Keep" not in page


def test_older_replies_go_in_small_groups_the_nearest_date_first_and_new_ones_at_once(google, tmp_path, monkeypatch):
    _more(tmp_path, "q2", "q3", "q4")
    _on(per_day=2)
    _more(tmp_path, "q5", created="2999-01-01T00:00:00Z")
    days = {"q1": None, "q2": -3, "q3": 9, "q4": 2, "q5": None}
    from app import technical_query_inbox

    monkeypatch.setattr(technical_query_inbox, "describe", lambda _c, rows, *_a, **_k: {r["id"]: {"days_left": days[r["id"]], "on_record": None} for r in rows})
    assert M.waiting() == [("q5", False), ("q4", True), ("q3", True)]
    assert M.run_once(google.client) == 3 and M.waiting() == []
    monkeypatch.setattr(M, "MOST_A_DAY", 3)
    _more(tmp_path, "q6", created="2999-01-01T00:00:00Z")
    days["q6"] = None
    assert M.waiting() == []


def test_a_reply_on_record_a_small_ai_or_an_unfinished_one_is_left_out(google, monkeypatch):
    from app import technical_query_approval, technical_query_inbox, technical_query_unfinished

    _on()
    for module, name, value in ((technical_query_approval, "small_ai", lambda _d: True), (technical_query_unfinished, "stored", lambda _d: True),
                                (technical_query_inbox, "describe", lambda *_a, **_k: {"q1": {"on_record": {"state": "replied"}}})):  # fmt: skip
        with monkeypatch.context() as only:
            only.setattr(module, name, value)
            assert M.waiting() == []
    assert M.waiting() == [("q1", True)]


@pytest.mark.parametrize("address", ["bob@contractor.test", "bob@sub.contractor.test", "a@gmail.com, b@gmail.com", "Eng <a@gmail.com>", "", None])
def test_an_address_of_a_contractors_company_or_no_plain_address_is_refused(google, address):
    with pytest.raises(HTTPException) as got:
        _on(address)
    assert got.value.status_code == 409 and M.address_now() is None


def test_an_address_that_sent_a_query_needs_the_administrators_word_and_a_listed_contractor_is_never_used(google):
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET from_address=?", (ENGINEER,))
    with pytest.raises(HTTPException) as got:
        api.put_check_mail(api.CheckMailIn(address=ENGINEER, own_engineer=False, on=True), ADMIN)
    assert got.value.detail["message"] == M.SEEN_WORDS
    _on()
    assert M.address_now() == ENGINEER
    with db.connect() as conn:
        conn.execute("INSERT INTO query_routing_rules(id,match_type,match_value,created_at) VALUES ('r','address',?,'x')", (ENGINEER,))
    assert M.run_once(google.client) == 0 and google.sent == []


def test_only_an_administrator_sees_or_sets_it(google):
    someone = access.AccessScope("u2", frozenset())
    for call in (lambda: api.get_check_mail(someone), lambda: api.put_check_mail(api.CheckMailIn(), someone)):
        with pytest.raises(HTTPException) as got:
            call()
        assert got.value.status_code == 403


def test_the_sender_is_refused_when_that_person_is_no_administrator_any_more(google, monkeypatch):
    _on()
    monkeypatch.setattr(access, "scope_for_user", lambda _u: access.AccessScope("u1", frozenset()))
    assert M.run_once(google.client) == 0 and google.sent == []


def test_the_last_check_refuses_another_address_a_second_line_or_a_changed_reply(google):
    from app.technical_query_send import NotSent

    _on()
    client = google.client("mb")
    for raw in (b"To: x@gmail.com\r\nSubject: s [check 0123456789]\r\n\r\nx", f"To: {ENGINEER}\r\nCc: x@gmail.com\r\nSubject: s [check 0123456789]\r\n\r\nx".encode(),
                f"To: {ENGINEER}, x@gmail.com\r\nSubject: s [check 0123456789]\r\n\r\nx".encode(), f"To: {ENGINEER}\r\nSubject: s [check 0123456789]\r\n\r\nx".encode()):  # fmt: skip
        with pytest.raises(NotSent):
            client.send_check(raw, mailbox_address=OWN, still=lambda: True)
    google.address = "other@example.com"
    assert M.run_once(google.client) == 0
    google.address = OWN
    assert google.sent == []


def test_a_reply_changed_a_moment_ago_is_not_sent(google, monkeypatch):
    _on()
    monkeypatch.setattr(M, "_stands", lambda *_a: False)
    assert M.send("q1", client_for=google.client) == M.FAILED and google.sent == []


@pytest.mark.parametrize(("fault", "state"), [(httpx.ReadTimeout("x"), M.UNCERTAIN), (503, M.UNCERTAIN), (400, M.FAILED), (httpx.ConnectError("x"), M.FAILED)])
def test_an_outcome_that_is_not_known_is_never_repeated_and_a_clear_refusal_waits(google, fault, state):
    _on()
    google.fault = fault
    assert M.send("q1", client_for=google.client) == state
    google.fault = None
    assert M.run_once(google.client) == 0 and google.sent == [] and _shown()[0]["state"] == state
    with db.connect() as conn:
        conn.execute("UPDATE query_check_mails SET created_at='2026-12-02T00:00:00Z'")
    assert M.run_once(google.client) == (state == M.FAILED)


def test_google_away_costs_no_reply_a_try_and_a_reply_given_up_is_counted(google):
    _on()
    google.away = True
    for _ in range(8):
        assert M.run_once(google.client) == 0
    google.away = False
    assert _shown() == [] and M.waiting() == [("q1", True)]
    google.fault = 400
    for n in range(M.MOST_TRIES):
        assert M.send("q1", client_for=google.client) == M.FAILED
        with db.connect() as conn:
            conn.execute("UPDATE query_check_mails SET created_at=?", (f"2026-12-02T00:0{n}:00Z",))
    google.fault = None
    assert M.run_once(google.client) == 0 and api.get_check_mail(ADMIN)["gave_up"] == 1


def test_a_reply_that_cannot_be_made_never_stops_the_next_one(google, tmp_path, monkeypatch):
    _more(tmp_path, "q2")
    _on()
    real = M.made_for
    monkeypatch.setattr(M, "made_for", lambda q, scope: real(q, scope) if q == "q2" else 1 / 0)
    assert M.run_once(google.client) == 1 and _shown()[0]["state"] == M.FAILED


def test_a_letter_that_is_no_tq_or_cfc_is_never_mailed(google):
    _on()
    for subject in ("Notice of Claim - delay cost arising from ABC-XYZ-CO-TQ-00012", "Without prejudice: our TQ-0045 and Article 5", "FW: Legal letter (see CFC-0007)",
                    "Delay cost arising from TQ-12", "TQ-12_Extension_of_time", "TQ-12 dispute", "Entitlement-to-cost-TQ-77", "TQ-12 - EOT", "TQ-12 Additional costs", "TQ-12 Request for payment"):  # fmt: skip
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET subject=?", (subject,))
        assert M.waiting() == [] and M.send("q1", client_for=google.client) == "" and google.sent == [], subject
        assert api.get_check_mail(ADMIN)["left_out"] == 1
    for subject in ("Re: ABC-XYZ-CO-TQ-00012 - PIPING_Seal plan", "New technical query: CFC-7 pump seal", "FW: Request for clarification No. TQ-7", "TQ-12 Cable termination and reactive power compensation"):
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET subject=?", (subject,))
        assert M.waiting() == [("q1", True)], subject
    for subject in ("Claim under ABC-XYZ-CO-TQ-00012", "Delay cost arising from ABC-XYZ-CO-TQ-00012"):  # it came into a real query's conversation
        with db.connect() as conn:
            conn.execute("UPDATE query_messages SET subject=?", (subject,))
        assert M.waiting() == [], subject
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET subject='TQ-7'")
    for kind in (None, "LTR", "NCR", ""):
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET ref_type=?", (kind,))
        assert M.waiting() == [] and M.send("q1", client_for=google.client) == "" and google.sent == []


def _points(answer, model="claude-x", **evidence):
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET answer=?, model=?", (answer, model))
        for name, value in evidence.items():
            conn.execute(f"UPDATE query_evidence SET {name}=?", (value,))
    return M.open_points(M.made_for("q1", ADMIN)[0])


def test_every_reason_that_holds_an_approval_is_in_the_mail_and_only_small_checks_look_ready(google):
    from app import technical_query_auto as A
    from app import technical_query_decide as D
    from app import technical_query_unsupported as US
    from app.technical_query_second_look import DOUBT

    good = "COMPANY accepts seal flush plan 53B [S1]."
    assert _points(good, supersession_state="current") == ([], [])
    for label in (A.SOURCE_LABEL, US.UNSUPPORTED_LABEL, US.POSITION_LABEL, "(no source given for this - to be checked)", "(not confirmed in the sources - to be checked)", "(to be checked)"):
        decide, check = _points(f"{good}\nPlan 54 is refused {label}.")
        assert len(decide) == 1 and check == [] and "Plan 54 is refused" in decide[0], label
        assert "delete the label" not in decide[0] and "labelled" not in decide[0]
    notes = "\n\n**Notes for the engineer (not sent)**\n- "
    for start in (D.HELD, D.NOT_DECIDED, D.EXCEPTION_OPEN, D.SETTLE_FIRST, D.CONFLICT_OPEN, "_Decide first:_ "):
        decide, check = _points(f"{good}{notes}{start}invented point.")
        assert len(decide) == 1 and decide[0].endswith("invented point.") and check == [], start
    assert _points(f"{good}{notes}{DOUBT}plan 53B.")[1][0].startswith("Look at this sentence")
    assert "replaced by a newer revision" in _points(good, supersession_state="superseded")[0][0]
    assert "revisions in use" in _points(good, supersession_state="unknown")[1][0]
    assert "no source" in _points("COMPANY accepts seal flush plan 53B.", evidence_state="rejected")[0][-1]


def test_the_line_of_a_second_writing_stands_apart_from_the_points_to_decide(google):
    """True of two replies in three, it hid the points a person must really settle (audit, 28 Dec 2026, T17). Alone it stays a point."""
    from app import technical_query_auto
    from app.technical_query_decide import SETTLE_FIRST
    from app.technical_query_second_reader import REWRITTEN

    letter, line = "COMPANY accepts seal flush plan 53B [S1].\n\n**Notes for the engineer (not sent)**\n", f"- {SETTLE_FIRST}{REWRITTEN}"
    decide, check = _points(f"{letter}- {SETTLE_FIRST}which paint applies.\n{line}")
    assert len(decide) == 1 and "which paint applies" in decide[0] and sum(REWRITTEN in x for x in check) == 1
    raw, _kind = M.compose(*M.made_for("q1", ADMIN), to=ENGINEER, code="0123456789")
    text = " ".join(email.message_from_bytes(raw, policy=policy.default).get_body(("plain",)).get_content().split())
    assert text.count("nobody has read it again") == 1 and "The letter was written a second time" in text
    decide, check = _points(letter + line)
    assert len(decide) == 1 and REWRITTEN in decide[0] and not any(REWRITTEN in x for x in check)
    held = {"answer": f"{letter}- {SETTLE_FIRST}which paint applies.\n{line}", "model": "claude-x"}
    assert technical_query_auto.SETTLE_REASON in technical_query_auto.approval_reasons(held)


def test_the_mail_names_the_paper_behind_a_mark_and_speaks_to_someone_without_the_app(google):
    notes = "\n\n**Notes for the engineer (not sent)**\n- Decide first: whether plan 53B stands [S1].\n- See also [S7]."
    with db.connect() as conn:
        conn.execute("UPDATE query_evidence SET locator='6.4', supersession_state='current'")
        conn.execute("UPDATE technical_queries SET confirmed_question=?", ("1. Give the paint colour.\n2. Is seal flush plan 53B accepted?\n3. Which crane lifts the vessel?",))
        conn.execute("UPDATE query_drafts SET model='claude-x', answer=?, citations_json=json_set(citations_json, '$[0].pages', 'pages 3-4')",
                     ("COMPANY accepts seal flush plan 53B [S7, S1]." + notes,))  # fmt: skip
    raw, kind = M.compose(*M.made_for("q1", ADMIN), to=ENGINEER, code="0123456789")
    text = email.message_from_bytes(raw, policy=policy.default).get_body(("plain",)).get_content()
    assert kind == M.DECIDE and "[S1] SYN-SPEC, clause 6.4, pages 3-4\n" in text and "[S7] " not in text
    assert "Look whether questions 1, 3 are answered." in text and "in this app" not in text
    assert M._mark("The question names TQ-90044. Read it in this app before you reply.").startswith(M.IN_THE_APP)
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET answer='COMPANY accepts seal flush plan 53B [S1].', unresolved_json='[]'")
    raw, _kind = M.compose(*M.made_for("q1", ADMIN), to=ENGINEER, code="0123456789")
    assert "PAPERS BEHIND" not in email.message_from_bytes(raw, policy=policy.default).get_body(("plain",)).get_content()  # no mark, no list


def test_the_marks_of_the_page_are_in_the_mail(google):
    """The engineer works from the mail alone: what the page says beside the reply is said there."""
    from app import technical_query_reply_checks as RC

    good = "COMPANY accepts seal flush plan 53B [S1]."
    def with_mark(mark):
        with db.connect() as conn:
            conn.execute("UPDATE query_drafts SET unresolved_json=?", (json.dumps([mark]),))
        return _points(good, supersession_state="current")

    for mark in (RC.CUT_OFF_MARK, RC.MID_SENTENCE_MARK, RC.REMOVED_MARK + "3", RC.CONCLUSION_MARK + "not acceptable.", "The AI ran out of room.", "Contract conflict: two parts differ."):
        decide, check = with_mark(mark)
        assert len(decide) == 1 and check == [] and "then approve" not in decide[0], mark
    for mark in ("Source check not run: no AI answered. Check the sources yourself, then approve.", "The AI found no support in S1. Check that source, then approve.",
                 "Clause check: 5.1 was not found.", "Revision check: a newer one may exist.", "Design responsibility: see 4.2."):  # fmt: skip
        decide, check = with_mark(mark)
        assert decide == [] and len(check) == 1 and "then approve" not in check[0], mark
    for state in ("conflicting", "ambiguous", "needs_review"):
        assert len(_points(good, evidence_state=state)[0]) >= 1, state


def test_an_open_point_found_later_is_mailed_although_the_letter_is_the_same(google):
    _on()
    _points("COMPANY accepts seal flush plan 53B [S1].", supersession_state="current")
    assert M.run_once(google.client) == 1 and _shown()[0]["kind"] == M.READY
    new = "INSERT INTO query_drafts(id,query_id,version,answer,citations_json,model,created_at) SELECT ?,query_id,?,answer||?,citations_json,model,'2026-12-01T00:00:00Z' FROM query_drafts WHERE version=1"
    with db.connect() as conn:
        conn.execute(new, ("d2", 2, "\n\n**Notes for the engineer (not sent)**\n- Decide this first, two papers differ."))
    assert M.run_once(google.client) == 1 and _shown()[0]["kind"] == M.DECIDE
    with db.connect() as conn:
        conn.execute(new, ("d3", 3, "\n\n**Notes for the engineer (not sent)**\n- Decide this first, two papers differ still."))
    assert M.run_once(google.client) == 0


def test_a_record_made_to_try_the_app_is_never_mailed(google):
    with db.connect() as conn:
        assert M.left_out(conn, "q1") is None
        conn.execute("UPDATE technical_queries SET discipline_code='TEST'")
        assert M.left_out(conn, "q1") == M.OTHER_PAPER


def test_a_reply_that_rests_on_the_clients_register_stays_here(google):
    from app import claude_approved

    _on()
    with db.connect() as conn:
        conn.execute("UPDATE documents SET filename=?", (f"{claude_approved.REGISTER_NAME_KEY} (2).pdf",))
    assert M.waiting() == [] and M.send("q1", client_for=google.client) == "" and google.sent == []


def test_a_date_the_app_is_not_sure_of_is_no_date_in_the_mail(google):
    item, made = M.made_for("q1", ADMIN)
    for state, said in (("confirmed", True), ("form", True), ("uncertain", False), ("none", False)):
        parts = M.sections({**item, "inbox": {"deadline": "2026-12-31", "deadline_state": state}}, made, [], [])
        assert ("Answer due", ["31 December 2026"], False) in parts if said else not any(h == "Answer due" for h, *_ in parts)


def test_the_engineers_answer_is_shown_and_changes_nothing(google):
    _on()
    M.run_once(google.client)
    quoted = google.mail().get_body(("plain",)).get_content()
    _answer(google, f"Not right: use plan 54.\r\n\r\nThe rest is fine.\r\n\r\nOn Fri, 25 Dec 2026 at 09:00 <{OWN}>\r\nwrote:\r\n> --- {M.ABOVE} ---\r\n> {quoted[:40].replace(chr(10), chr(10) + '> ')}")
    assert M.read_answers(google.client("mb")) == 1 and M.read_answers(google.client("mb")) == 0
    assert [a["words"] for a in _shown()[0]["answers"]] == ["Not right: use plan 54.\n\nThe rest is fine."]
    item = api.get_technical_query("q1", ADMIN)
    assert item["status"] == "awaiting_review" and item["check_mails"][0]["answers"] and len(item["drafts"]) == 1
    assert ENGINEER not in str(item["check_mails"])


@pytest.mark.parametrize("text", [
    "Point 1: use 54.\nFrom: table 5 take 10 mm.\nPoint 2: not accepted.",
    "1. Not right.\nOn item 3 the contractor wrote:\nthat 53B is fine. Reject it.",
    "1. OK\n> 50 mm is needed.\nPoint 2 reject.",
    "Sent: wrong drawing. Reject.",
    "On point 2 the flow is 5 m3/h @ 45 degC",
])  # fmt: skip
@pytest.mark.parametrize("tail", [
    "",
    f"On Fri, 25 Dec 2026 at 09:00, Desk <{OWN}> wrote:\n\n> \n> ",
    f"On Fri, 25 Dec 2026 at 09:00, Desk\n<{OWN}> wrote:\n\n> ",
    f"________________________________\nFrom: Desk <{OWN}>\nSent: Friday, 25 December 2026 09:00\nTo: Eng <{ENGINEER}>\nSubject: Please check\n\n",
])  # fmt: skip
def test_no_line_of_the_engineer_is_cut_away(google, text, tail):
    _on()
    M.run_once(google.client)
    _answer(google, f"{text}\n\n{tail}--- {M.ABOVE} ---\n> THE REPLY\n")
    M.read_answers(google.client("mb"))
    assert _shown()[0]["answers"][0]["words"] == text


def _words(google, text, **kw):
    message = email.message.EmailMessage()
    message.set_content(text, **kw)
    return M.own_words(message)


def test_no_word_is_lost_without_a_sign(google):
    assert _words(google, "1. OK\n> 50 mm is needed.\nPoint 2 reject.\n\n> old\n> old") == "1. OK\n> 50 mm is needed.\nPoint 2 reject."
    assert _words(google, "1. OK.\nOn item 3 the contractor wrote:\nReject it.") == "1. OK.\nOn item 3 the contractor wrote:\nReject it."
    text = "Not OK.\nOn the seal data ask vendor@seal.test first."
    assert _words(google, f"{text}\n\nOn Fri, Desk <{OWN}> wrote:\n> --- {M.ABOVE} ---") == text and _words(google, text) == text
    below = _words(google, f"See below.\n\n> --- {M.ABOVE} ---\n> 1. Point\nREJECT this\n> 2. Point")
    assert below == "See below.\n(There is also text below the line: open the mailbox to read it.)"
    long = _words(google, "word " * 3000 + "LAST POINT REJECT")
    assert long.endswith("(Cut here: open the mailbox to read the rest.)")
    message = email.message.EmailMessage()
    message.set_content("")
    message.add_alternative("<table><tr><td>2</td><td>Reject</td></tr></table>", subtype="html")
    assert M.own_words(message) == "2 Reject"


def test_the_engineers_other_spelling_and_an_unproven_mail(google):
    _on()
    M.run_once(google.client)
    name, _at, domain = ENGINEER.partition("@")
    other = f"{name.replace('.', '')}@{domain}"
    assert not M._same_person("eng_@outlook.com", "eng@outlook.com") and M._same_person("Eng@outlook.com", "eng@outlook.com")
    assert M.ours("t1", "x", other) and not M.ours("t1", "x", "") and not M.ours("t1", "x", f"x{ENGINEER}")
    google.answers["t1"] = {"a1": f"Authentication-Results: {GOOD}\r\nFrom: {other}\r\n\r\nFine".encode(),
                            "a2": f"From: {ENGINEER}\r\n\r\nSecret words".encode()}  # fmt: skip
    M.read_answers(google.client("mb"))
    assert {a["words"] for a in _shown()[0]["answers"]} == {"Fine", M.UNPROVEN}


def test_the_apps_own_mailbox_is_refused_and_a_lost_administrator_is_said(google, monkeypatch):
    _on()
    assert M.address_refusal(OWN, True) is not None
    monkeypatch.setattr(M, "_sender", lambda: None)
    assert api.get_check_mail(ADMIN)["problem"] == M.NO_SENDER


def test_one_conversation_that_cannot_be_read_never_hides_the_others(google, tmp_path):
    _more(tmp_path, "q2")
    _on()
    assert M.run_once(google.client) == 2
    google.gone = {"t1"}
    google.answers["t2"] = {"a2": f"Authentication-Results: {GOOD}\r\nFrom: {ENGINEER}\r\nDate: Thu, 24 Dec 2026 10:00:00 +0300\r\nContent-Type: text/plain; charset=x-unknown-9\r\n\r\nOK".encode()}
    M.read_answers(google.client("mb"))
    with db.connect() as conn:
        found = [dict(r) for r in conn.execute("SELECT words, at FROM query_check_answers")]
    assert found == [{"words": found[0]["words"], "at": "2026-12-24T07:00:00Z"}] and found[0]["words"] in ("OK", M.UNREADABLE)


def test_a_file_with_the_answer_is_said(google):
    _on()
    M.run_once(google.client)
    message = email.message.EmailMessage()
    message["From"], message["Authentication-Results"] = ENGINEER, GOOD
    message.set_content("See my marks.")
    message.add_attachment(b"x", maintype="application", subtype="pdf", filename="marks.pdf")
    google.answers["t1"] = {"a1": message.as_bytes()}
    M.read_answers(google.client("mb"))
    assert _shown()[0]["answers"][0]["words"] == "See my marks.\n(1 file attached: open the mailbox to see it.)"


def test_hostile_mail_text_is_read_quickly():
    import time

    for body, kind in (("<style" * 60_000, "html"), ("<p" * 150_000, "html"), ("On " * 100_000, "plain"), ("On a\n" * 60_000, "plain"), ("> \n" * 100_000, "plain"), ("-\n" * 190_000, "plain"), ("\n" * 390_000, "plain")):
        message = email.message.EmailMessage()
        message.set_content(body, subtype=kind)
        began = time.perf_counter()
        M.own_words(message)
        assert time.perf_counter() - began < 3, (kind, body[:8])


def test_an_answer_in_html_reads_as_lines(google):
    _on()
    M.run_once(google.client)
    _answer(google, f"<div>OK</div><br><div>One word &amp; more</div><blockquote>--- {M.ABOVE} ---<p>THE REPLY</p></blockquote>", kind="html")
    M.read_answers(google.client("mb"))
    assert _shown()[0]["answers"][0]["words"] == "OK\n\nOne word & more"


@pytest.mark.parametrize("kw", [
    {"sender": "someone@gmail.com"},
    {"results": "mx.google.com; dkim=fail; dmarc=fail header.from=gmail.com"},
    {"results": "evil.test; dmarc=pass header.from=gmail.com"},
    {"results": "mx.google.com; dmarc=pass header.from=gmail.com.evil.test"},
    {"results": "mx.google.com; dmarc=fail header.from=gmail.com\r\nAuthentication-Results: mx.google.com; dmarc=pass header.from=gmail.com"},
    {"results": 'mx.google.com; spf=pass smtp.mailfrom="a\\"; dmarc=pass header.from=gmail.com; \\""@evil.test'},
    {"results": 'mx.google.com; dmarc=fail smtp.mailfrom="dmarc=pass header.from=gmail.com"@evil.test'},
    {"results": 'mx.google.com; spf=pass smtp.mailfrom="x; dmarc=pass header.from=gmail.com; y"@evil.test; dmarc=fail header.from=gmail.com'},
    {"extra": "Auto-Submitted: auto-replied\r\n"},
    {"extra": f"From: {ENGINEER}\r\n"},
])  # fmt: skip
def test_a_mail_that_is_not_surely_the_engineers_is_not_shown(google, kw):
    _on()
    M.run_once(google.client)
    _answer(google, "OK", **kw)
    M.read_answers(google.client("mb"))  # a mail in the engineer's name that is not proven is said, without a word of it
    assert [a["words"] for a in _shown()[0]["answers"]] in ([], [M.UNPROVEN])


def test_neither_the_check_nor_its_answer_is_taken_for_a_new_query(google):
    _on()
    M.run_once(google.client)
    subject = str(google.mail()["Subject"])
    for thread, line in (("t1", "anything"), ("other", f"Re: {subject}")):
        message = GmailMessage("m9", thread, ENGINEER, [OWN], [], line, "OK", None, [], ("L1",))
        assert gmail_worker.skip_reason(message, "L1", OWN) == gmail_worker.CHECK_MAIL
    contractor = GmailMessage("m9", "t1", "Bob <bob@contractor.test>", [OWN], [], f"Re: {subject}", "TQ-0999", None, [], ("L1",))
    assert gmail_worker.skip_reason(contractor, "L1", OWN) is None  # a real query is taken in, whatever it quotes
    other = GmailMessage("m9", "t77", ENGINEER, [OWN], [], "TQ-0999 a new question [check 0000000000]", "x", None, [], ("L1",))
    assert gmail_worker.skip_reason(other, "L1", OWN) is None


def test_the_send_permission_is_offered_while_the_lane_is_open_and_refused_when_both_are_shut(google, monkeypatch):
    monkeypatch.setattr(gmail_auth, "_config", lambda: ("invented-client", "http://127.0.0.1:8000/x"))
    with pytest.raises(technical_queries.FeatureOff):  # not before an administrator switched the check on
        gmail_auth.start("u1", "mb")
    assert api.get_check_mail(ADMIN)["can_grant"] is False
    _on()
    assert "gmail.send" in gmail_auth.start("u1", "mb") and "gmail.send" not in gmail_auth.start("u1")
    monkeypatch.setattr(settings, "technical_query_check_mail_enabled", False)
    with pytest.raises(technical_queries.FeatureOff):
        gmail_auth.start("u1", "mb")


def test_no_address_and_no_word_of_the_mail_reach_a_log_or_the_history(google, caplog):
    caplog.set_level(logging.DEBUG)
    _on()
    google.fault = httpx.ReadTimeout("x")
    M.run_once(google.client)
    with db.connect() as conn:
        said = " ".join(str(tuple(r)) for table in ("query_events", "audit_events") for r in conn.execute(f"SELECT * FROM {table}"))
    for word in (ENGINEER, "seal flush"):
        assert word not in caplog.text and word not in said


def test_the_day_starts_at_midnight_in_saudi_arabia():
    assert M._day_start().endswith("T21:00:00Z") and M._day_start() <= M._z(datetime.now(UTC))


def _drawn(paras, **changed):
    import html
    import re

    from app import technical_query_check_mail_page as P

    given = dict(above=M.ABOVE, kind=M.DECIDE, name="TQ-1", ref_type="TQ", about="An invented seal", due="31 December 2026", how=["Answer.", "Nothing went out."], points=[], check=[],
                 question=["1. Is it accepted?"], paras=paras, version=2, notes=["A note."], papers=["[S1] A paper"])  # fmt: skip
    page = P.page(**{**given, **changed})
    return page, " ".join(html.unescape(re.sub(r"<[^<>]+>", " ", page)).split())


def _para(text, prefix="", bold=False):
    from app.technical_query_return import Para

    return Para([(text, bold, False)], prefix)


def test_the_look_of_the_mail_keeps_every_word_of_the_letter_in_its_order_and_escapes_it():
    letter = [_para("Company evaluation", bold=True), _para("COMPANY accepts plan 53B for pump <b>P-1</b>. Plan 11 gives no barrier liquid, see clause 4.2."), _para("The second pump stays as it is."),
              _para("Resolution / instruction", bold=True), _para("Correct the data sheet.", "1. "), _para("Fit it at no cost to COMPANY and stop work until then.", "2. "),
              _para("No added cost or time, because clause 1.2 already asks for this seal."), _para("Next step: send it for review."),
              _para("Information required from the contractor", bold=True), _para("The seal drawing.", "1. "), _para("Basis", bold=True), _para("Schedule X, clause 1.2.", "- ")]  # fmt: skip
    page, text = _drawn(letter, points=["Decide first: which revision stands."])
    said = ["1 point needs your decision", "Which revision stands.", "What we decide and why", "COMPANY accepts plan 53B for pump <b>P-1</b>.", "Plan 11 gives no barrier liquid, see clause 4.2.",
            "The second pump stays as it is.", "What the contractor does next 1. Correct the data sheet.", "2. Fit it at no cost to COMPANY and stop work until then.", "Cost or time is named here No added cost or time, because clause 1.2",
            "Next step: send it for review.", "What the contractor must send 1. The seal drawing.", "What it rests on - Schedule X, clause 1.2.", "1. Is it accepted?", "A note."]  # fmt: skip
    whole = text.index("The reply (version 2)")
    places = [text.index(x, 0 if n < 2 else whole) for n, x in enumerate(said)]
    assert places == sorted(places) and "<b>P-1</b>" not in page and page.count("Cost or time is named here") == 1
    assert "http" not in page and "<img" not in page and "underline" not in page


def test_a_letter_without_headings_is_drawn_whole_and_a_point_keeps_its_minus_sign_and_its_unit():
    page, text = _drawn([_para("The seal is accepted."), _para("Install it before start-up.")], points=["Decide first -5 or -10 as the lowest temperature.", "Decide first: mm or inch?"])
    assert "The seal is accepted. Install it before start-up." in text and "What we decide" not in text
    assert "-5 or -10 as the lowest" in text and "mm or inch?" in text and "Mm or" not in text


def test_a_long_subject_is_cut_at_a_word_with_a_mark(monkeypatch):
    from app import technical_query_about

    seen = {}
    monkeypatch.setattr(technical_query_about, "line", lambda item: "invented " * 60)
    monkeypatch.setattr("app.technical_query_check_mail_page.page", lambda **said: seen.update(said) or "")
    monkeypatch.setattr(M, "sections", lambda *_a: [("How to answer", ["x"], False), ("The question", ["x"], False)])
    M.as_html(M.READY, {"drafts": [{"version": 1}], "ref": "TQ-1", "ref_type": "TQ"}, {"paras": []}, [], [])
    assert len(seen["about"]) <= 300 and seen["about"].endswith("invented \u2026")


def test_a_decision_is_never_filed_under_cost_and_the_cost_title_covers_the_cost_sentences_alone():
    letter = [_para("Company evaluation", bold=True), _para("COMPANY does not accept the substitute valve, whose cost is for the contractor. The listed valve stays."), _para("COMPANY accepts the gasket."),
              _para("Resolution / instruction", bold=True), _para("Corrections are at the contractor's own cost. The contractor shall stop work until COMPANY has approved the drawing.")]  # fmt: skip
    page, text = _drawn(letter)
    box = page[page.index("Cost or time is named here"):]
    assert page.count("Cost or time is named here") == 1 and "own cost" in box[: box.index("</table>")] and "stop work" not in box[: box.index("</table>")]
    assert text.index("does not accept") < text.index("accepts the gasket") < text.index("Cost or time is named here") < text.index("shall stop work")
    refused, accepted = (page[: page.index(x)].rsplit("<p", 1)[1].split(">")[0] for x in ("COMPANY does not accept", "COMPANY accepts the gasket"))
    assert refused == accepted  # both drawn alike


def test_a_heading_with_words_of_its_own_keeps_them_and_a_decimal_is_not_eaten():
    page, text = _drawn([_para("Company evaluation", bold=True), _para("Yes."), _para("Information required from the contractor by 5 January", bold=True), _para("The drawing.")], points=["Decide first .5 mm or .6 mm"])
    assert "Information required from the contractor by 5 January The drawing." in text and ".5 mm or .6 mm" in text and "overflow-wrap:anywhere" in page


def test_a_bold_line_of_the_letter_with_nothing_under_it_is_drawn_and_a_condition_stays_with_its_cost_sentence():
    line = "Information required from the vendor is missing, so item 2 is not accepted."
    page, text = _drawn([_para("Company evaluation", bold=True), _para("The lining is accepted."), _para(line, bold=True), _para("Resolution / instruction", bold=True),
                         _para("No additional cost applies to COMPANY. However, this holds only when the change was notified in time.")])  # fmt: skip
    assert line in text and "Cost or time is named here" not in page and "applies to COMPANY. However, this holds" in text


def test_a_point_names_its_papers_under_it_and_a_long_question_ends_after_a_sentence_with_a_mark():
    page, text = _drawn([_para("Yes.")], points=["Contract conflict ([S1] and [S2]): which height stands?", "confirm the yard [S2]: \u201c- Two yards (quote not in the source - to be checked)\u201d"], notes=["The yard is old [S3]."],
                        papers=["[S1] Plan, page 1", "[S2] Invented plan, page 4", "[S3] Invented list, page 9"], question=["Page 2 of 3", "Page 2 of 3 is missing. " + "One two three. " * 100])  # fmt: skip
    assert "Contract conflict ([S1] and [S2]): which height stands? [S1] Plan, page 1 [S2] Invented plan, page 4" in text
    assert "Confirm the yard [S2]: \u201cTwo yards (these words were not found in the source)\u201d [S2] Invented plan" in text and text.count("[S1] Plan") == 1
    assert "Page 2 of 3 is missing. One two three." in text and text.count("Page 2 of 3") == 1 and "One two three. \u2026 It goes on." in text
    assert "How our reply opens Yes. The whole reply stands below." in text


def test_the_points_of_the_apps_own_checks_stand_apart_from_the_decisions(monkeypatch):
    seen = {}
    monkeypatch.setattr("app.technical_query_check_mail_page.page", lambda **said: seen.update(said) or "")
    monkeypatch.setattr(M, "sections", lambda *_a: [("How to answer", ["x"], False), ("The question", ["x"], False)])
    item = {"drafts": [{"version": 1}], "ref_type": "TQ", "subject": "An invented seal"}
    M.as_html(M.DECIDE, item, {"paras": []}, ["Decide first: which one.", "A sentence has no source."], ["Look at it.", M.REVISIONS])
    assert (seen["points"], seen["check"], seen["how"][-1]) == (["Decide first: which one."], ["A sentence has no source.", "Look at it."], M.REVISIONS)
    asked = ["Contract conflict ([S1]): which.", "Two sources of this query disagree. Decide which one stands.", "One request of the contractor is not decided yet.", "COMPANY has a point of its own to settle before this reply goes."]
    M.as_html(M.DECIDE, item, {"paras": []}, [*asked, "A sentence has no source."], [])
    assert (seen["points"], seen["check"]) == (asked, ["A sentence has no source."])
    M.as_html(M.DECIDE, item, {"paras": []}, ["A sentence has no source."], [])
    assert (seen["points"], seen["check"]) == (["A sentence has no source."], [])


def test_a_listed_cost_line_has_the_cost_title_and_the_basis_stands_last():
    page, text = _drawn([_para("Company evaluation", bold=True), _para("Yes."), _para("Basis", bold=True), _para("Schedule X.", "- "), _para("Resolution / instruction", bold=True),
                         _para("The contractor shall fit it at no additional cost to COMPANY.", "- "), _para("No added cost or time applies.", "- ")])  # fmt: skip
    assert page.count("Cost or time is named here") == 1 and "Cost or time is named here No added cost or time applies." in text
    assert text.index("shall fit it") < text.index("No added cost") < text.index("What it rests on")


@pytest.mark.parametrize(("locator", "said"), [("7.1.9 If the party tells the other of such a", "clause 7.1.9, page 3"), ("7.1", "clause 7.1, page 3"), ("9000-SPEC-004, 7.1 Invented heading", "9000-SPEC-004, 7.1 Invented heading, page 3"),
                                                ("7.1.9(b)", "clause 7.1.9(b), page 3"), ("12 January 2024 letter", "12 January 2024 letter, page 3"), ("Annex B", "Annex B, page 3")])  # fmt: skip
def test_a_papers_clause_is_its_own_number_never_a_part_of_another(locator, said):
    item = {"drafts": [{"citations_json": '[{"label": "S1", "evidence_id": "e", "page": 3}]'}], "evidence": [{"id": "e", "source_name": "Plan", "locator": locator}]}
    assert M._sources(item, ["See [S1]."]) == [f"[S1] Plan, {said}"]


# ---------------------------------------------------------------------------------------------- the button beside the reply (owner, 25 Dec 2026)


def _button(user="u1"):
    with db.connect() as conn:
        draft = conn.execute("SELECT * FROM query_drafts WHERE query_id='q1' ORDER BY version DESC LIMIT 1").fetchone()
        status = conn.execute("SELECT status FROM technical_queries WHERE id='q1'").fetchone()[0]
    return M.by_hand({"id": "q1", "status": status, "drafts": [dict(draft)]}, user)


def _press(draft="d1", scope=ADMIN, approved=False):
    return api.query_check_mail_send("q1", api.CheckMailSendIn(draft_id=draft, approved=approved), scope)


def _draft_id():
    with db.connect() as conn:
        return conn.execute("SELECT id FROM query_drafts WHERE query_id='q1' ORDER BY version DESC LIMIT 1").fetchone()[0]


def test_the_button_says_the_one_reason_and_where_to_go(google, monkeypatch):
    assert _button()["go"] == M.SETTING and not _button()["can"]  # nobody switched it on
    _on()
    assert _button() == {"can": True, "why": None, "go": None, "mailbox_id": None}
    with db.connect() as conn:
        conn.execute("UPDATE gmail_mailboxes SET granted_scopes=?", (READ,))
    assert (_button()["go"], _button()["mailbox_id"], _button("u2")["mailbox_id"]) == (M.GOOGLE, "mb", None)  # only the person who connected it may ask Google
    with db.connect() as conn:
        conn.execute("DELETE FROM gmail_mailboxes")
    assert (_button()["why"], _button()["go"]) == (M.NO_MAILBOX, M.SETTING)
    monkeypatch.setattr(settings, "technical_query_check_mail_enabled", False)
    assert (_button()["why"], _button()["go"]) == (M.OFF_WORDS, None)


def test_a_press_sends_the_reply_once_to_the_stored_address_also_one_that_waits_in_no_line(google, monkeypatch):
    from app import technical_query_inbox, technical_query_send

    _on(per_day=0)
    monkeypatch.setattr(technical_query_send, "_gmail", google.client)
    describe = technical_query_inbox.describe
    with monkeypatch.context() as only:  # a reply on record: the line leaves it out, a person may still send it
        only.setattr(technical_query_inbox, "describe", lambda *a, **k: {i: {**line, "on_record": {"state": "company_text"}} for i, line in describe(*a, **k).items()})
        assert M.waiting() == []
        out = _press(_draft_id())
    assert len(google.sent) == 1 and google.mail()["To"] == ENGINEER and google.mail()["Cc"] is None and google.mail()["Bcc"] is None
    assert out["check_mails"][0]["state"] == "sent" and out["status"] == "awaiting_review"
    assert not out["check_send"]["can"]
    with pytest.raises(HTTPException) as again:
        _press(_draft_id())
    assert again.value.status_code == 409 and len(google.sent) == 1 and M.run_once(google.client) == 0
    with db.connect() as conn:
        assert conn.execute("SELECT actor_user_id FROM query_events WHERE event=?", (M.EVENT,)).fetchone()[0] == "u1"


def test_a_press_is_refused_for_another_version_a_decided_reply_and_a_full_day(google, monkeypatch):
    from app import technical_query_send

    _on()
    monkeypatch.setattr(technical_query_send, "_gmail", google.client)
    with pytest.raises(HTTPException) as old:
        _press("another-version")
    assert old.value.status_code == 409
    assert M.send("q1", client_for=google.client, pressed_by="u1", draft_id="another-version") == ""
    with monkeypatch.context() as only:
        only.setattr(M, "MOST_A_DAY", 0)
        assert not _button()["can"] and M.send("q1", client_for=google.client, pressed_by="u1") == ""
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved'")  # by its status only: no approval of this version is on record
    assert not _button()["can"] and google.sent == []
    assert M.send("q1", client_for=google.client, pressed_by="u1", draft_id="d-q1") != M.SENT and google.sent == []


def test_a_press_after_a_failed_try_or_a_fresh_edit_does_not_wait(google, monkeypatch):
    from app import technical_query_send

    _on()
    monkeypatch.setattr(technical_query_send, "_gmail", google.client)
    google.fault = 403
    assert M.run_once(google.client) == 0
    google.fault = None
    with db.connect() as conn:
        conn.execute("UPDATE gmail_mailboxes SET granted_scopes=?", (f"{READ} {SEND}",))
        conn.execute("UPDATE query_drafts SET version=2, created_at=?", (technical_queries.now(),))
    assert M.waiting() == [] and _button()["can"]
    _press(_draft_id())
    assert len(google.sent) == 1


def test_only_a_person_who_may_send_this_reply_sees_the_button_the_mail_or_sends_it(google, monkeypatch):
    _on()
    other = access.AccessScope("u9", frozenset({"d1"}), unrestricted=True, capabilities=frozenset())
    monkeypatch.setattr(api, "_may_review_mail", lambda _item, scope: scope is not other)
    assert api._safe_item(technical_queries.get("q1", None, True, True), other)["check_send"] is None
    for call in (lambda: _press(_draft_id(), other), lambda: api.query_check_mail_preview("q1", other)):
        with pytest.raises(HTTPException) as no:
            call()
        assert no.value.status_code == 403
    assert google.sent == []


def test_the_mail_is_seen_before_it_goes_without_an_address_or_a_code_and_writes_nothing_down(google):
    _on()
    seen = api.query_check_mail_preview("q1", ADMIN)
    assert "COMPANY accepts the proposed seal flush plan 53B" in seen["html"] and seen["attachment"].endswith("-DRAFT.docx")
    assert ENGINEER not in json.dumps(seen) and M.CODE.search(json.dumps(seen)) is None and google.sent == [] and _shown() == []


def test_ticking_a_sentence_keeps_the_answer_with_the_letter_and_another_letter_does_not(google):
    _on()
    assert M.run_once(google.client) == 1 and _shown()[0]["same_letter"]
    new = "INSERT INTO query_drafts(id,query_id,version,answer,citations_json,created_at) SELECT ?,query_id,?,answer || ?,citations_json,'2026-12-01T00:00:00Z' FROM query_drafts WHERE version=1"
    with db.connect() as conn:
        conn.execute(new, ("d2", 2, ""))
    assert _shown()[0]["same_letter"]
    with db.connect() as conn:
        conn.execute(new, ("d3", 3, "\nAnother sentence."))
    assert not _shown()[0]["same_letter"]


def test_the_page_opens_although_a_stored_row_cannot_be_read_and_only_an_administrator_is_led_to_the_setting(google):
    assert _button()["go"] == M.SETTING
    with db.connect() as conn:
        draft = dict(conn.execute("SELECT * FROM query_drafts").fetchone())
    off = M.by_hand({"id": "q1", "status": "awaiting_review", "drafts": [draft]}, "u2", is_admin=False)
    assert off["go"] is None and "An administrator" in off["why"]
    item = technical_queries.get("q1", None, True, True)
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET citations_json='{broken'")
    assert api._check_send(item, ADMIN)["can"] is False


def test_a_letter_that_may_show_the_contractor_a_way_to_a_claim_is_said_on_the_page(google):
    assert api.get_technical_query("q1", ADMIN)["claim_ways"] == []
    with db.connect() as conn:
        conn.execute("UPDATE query_drafts SET answer=replace(answer, 'COMPANY accepts', 'The contractor shall submit its claim within 30 days [S1]. This reply does not decide cost or time. COMPANY accepts')")
    assert api.get_technical_query("q1", ADMIN)["claim_ways"] == ["The contractor shall submit its claim within 30 days."]


def test_the_claim_hint_leaves_technical_sentences_alone_and_names_the_late_one():
    from app.letter_reply_checks import ways_to_a_claim

    for plain in ("Under Clause 7.2 of Schedule B, the invented valve can be of the single block type.", "CONTRACTOR shall install schedule 80 pipe and submit the revised line list.",
                  "CONTRACTOR shall submit the revised schedule of invented valves.", "This reply does not decide cost or time."):  # fmt: skip
        assert ways_to_a_claim(plain) == []
    for way in ("CONTRACTOR may ask for a change under clause 99.3.", "Its rights under clause 99.3 are untouched.", "CONTRACTOR may submit a claim for additional cost."):
        assert ways_to_a_claim(way) == [way]
    many = " ".join(f"CONTRACTOR may submit a claim for item {n}." for n in range(9))
    assert len(technical_query_position.claim_ways({"answer": f"**Resolution / instruction**\n\n{many}\n\n**Basis**\n\n- Invented paper, clause 1 [S1 \"may submit a claim for cost\"]. CONTRACTOR may claim costs."})) == 9
    assert technical_query_position.claim_ways({"answer": None}) == []

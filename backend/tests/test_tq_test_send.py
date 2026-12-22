"""The test copy of an approved technical-query reply to the engineer's OWN mailbox (owner, 26 Nov 2026): the exact address of the connected
mailbox the query came from or the one stored test address (22 Dec 2026) and no other, one To, never a Cc or Bcc, once per press, off by default, its own Google consent.
Invented values only (QN-0903, example.com); Gmail is a fake transport, no socket is opened."""

from __future__ import annotations

import base64
import email
import json
import logging
from email import policy
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import HTTPException

from app import access, db, gmail_auth, gmail_worker, technical_queries
from app import technical_query_eml as E
from app import technical_query_return as R
from app import technical_query_rulings as rulings
from app import technical_query_send as S
from app.api import technical_queries as api
from app.config import settings
from app.gmail_client import GmailApiClient

from .test_technical_queries import (
    temp_storage,  # noqa: F401 - the fixture is used by name
)
from .test_tq_return_document import FORM_A, docx
from .test_tq_return_document_routes import _seed

pytestmark = pytest.mark.usefixtures("temp_storage")
OWN = "tq.desk@example.com"
CONTRACTOR = "ann@example.com"
READ, SEND = gmail_auth.SCOPES[0], gmail_auth.SEND_SCOPE
ANYONE = access.AccessScope("u1", frozenset(), unrestricted=True)


@pytest.fixture(autouse=True)
def _on(monkeypatch):
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    monkeypatch.setattr(settings, "technical_query_test_send_enabled", True)

    def boom(*_a, **_k):
        raise AssertionError("a socket would have been opened")

    for name in ("request", "post", "get", "Client"):
        monkeypatch.setattr(httpx, name, boom)


class Google:
    """A fake Gmail: records every request; `answer` decides what the send request gives."""

    def __init__(self, address=OWN, answer=None):
        self.address, self.answer, self.requests = address, answer, []

    @property
    def sent(self) -> list[bytes]:
        return [
            base64.urlsafe_b64decode(k["json"]["raw"])
            for _m, url, k in self.requests
            if url.endswith("/messages/send")
        ]

    def __call__(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        request = httpx.Request(method, url)
        if url.endswith("/profile"):
            return httpx.Response(200, json={"emailAddress": self.address, "historyId": "9"}, request=request)
        assert url.endswith("/messages/send") and method == "POST"
        if isinstance(self.answer, Exception):
            raise self.answer
        code, body = self.answer or (200, {"id": "sent-1", "threadId": "t-9"})
        return httpx.Response(code, json=body, request=request)


@pytest.fixture
def google(monkeypatch):
    fake = Google()
    monkeypatch.setattr(S, "_gmail", lambda _id: GmailApiClient("invented-token", transport=fake))
    return fake


def _query(tmp_path, *, status="approved", scopes=f"{READ} {SEND}", state="active", **kw):
    _seed(tmp_path, status=status, form=docx(FORM_A), filename="QN-0903 form.docx", subject="TQ-0903 pump seal plan",
          sender=f"Ann Contractor <{CONTRACTOR}>", **kw)  # fmt: skip
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO gmail_mailboxes(id,owner_user_id,email,last_history_id,label_id,connection_state,connected_at,updated_at,granted_scopes)"
            " VALUES ('mb','u1',?,'h1','L1',?,'x','x',?)",
            (OWN, state, scopes),
        )
        conn.execute("UPDATE query_messages SET mailbox_id='mb', provider_thread_id='t-1' WHERE query_id='q1'")


def _press(scope=ANYONE, **kw):
    body = {"draft_id": "d-q1", "mailbox_id": "mb", "idempotency_key": "press-0001", "to": OWN, **kw}
    return api.prepare_query_send("q1", api.SendIn(**body), scope)


def _refused(scope=ANYONE, **kw) -> tuple[int, str]:
    with pytest.raises(HTTPException) as got:
        _press(scope, **kw)
    return got.value.status_code, got.value.detail["message"]


def _rows() -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM query_sends ORDER BY rowid")]


def _screen(scope=ANYONE) -> dict | None:
    return api.query_returned_document("q1", SimpleNamespace(query_params={}), None, scope)["test_send"]


def _nothing(google):
    assert google.requests == [] and _rows() == []


# ------------------------------------------------------------------------------------------------------------- the switches


def test_off_by_default_and_then_the_route_refuses_as_before_and_the_screen_is_told_nothing(tmp_path, google, monkeypatch):
    assert type(settings).model_fields["technical_query_test_send_enabled"].default is False
    _query(tmp_path)
    monkeypatch.setattr(settings, "technical_query_test_send_enabled", False)
    assert _refused() == (409, technical_queries.SEND_OFF_WORDS)
    assert _screen() is None
    _nothing(google)


def test_the_technical_query_switch_is_needed_too(tmp_path, google, monkeypatch):
    _query(tmp_path)
    monkeypatch.setattr(settings, "technical_queries_enabled", False)
    assert S.enabled() is False
    with pytest.raises(technical_queries.FeatureOff):
        GmailApiClient("invented-token", transport=google).send_raw(b"x")
    _nothing(google)


def test_the_client_itself_refuses_with_the_switch_off(google, monkeypatch):
    monkeypatch.setattr(settings, "technical_query_test_send_enabled", False)
    with pytest.raises(technical_queries.FeatureOff):
        GmailApiClient("invented-token", transport=google).send_raw(_raw())
    assert google.requests == []


# ------------------------------------------------------------------------------------------------- who it may be sent to


@pytest.mark.parametrize(
    ("extra", "words"),
    [
        ({"to": CONTRACTOR}, S.OTHER_ADDRESS_WORDS),
        ({"to": "someone@example.com"}, S.OTHER_ADDRESS_WORDS),
        ({"to": "tq.desk+x@example.com"}, S.OTHER_ADDRESS_WORDS),
        ({"to": f"{OWN}, {CONTRACTOR}"}, S.OTHER_ADDRESS_WORDS),
        ({"to": f"{OWN}\r\nBcc: {CONTRACTOR}"}, S.OTHER_ADDRESS_WORDS),
        ({"to": [OWN, CONTRACTOR]}, S.NO_COPY_WORDS),
        ({"to": [OWN, OWN]}, S.NO_COPY_WORDS),
        ({"to": None}, S.NO_COPY_WORDS),
        ({"to": []}, S.NO_COPY_WORDS),
        ({"cc": CONTRACTOR}, S.NO_COPY_WORDS),
        ({"cc": [OWN]}, S.NO_COPY_WORDS),
        ({"bcc": [CONTRACTOR]}, S.NO_COPY_WORDS),
    ],
)
def test_every_other_recipient_is_refused_before_google_is_called(tmp_path, google, extra, words):
    _query(tmp_path)
    assert _refused(**extra) == (409, words)
    assert "until the owner approves sending" in words
    _nothing(google)


def test_the_policy_is_one_function_and_compares_the_plain_address():
    assert S.recipient_refusal(OWN, to="TQ.Desk@Example.com") is None
    assert S.recipient_refusal(OWN, to=f"Desk <{OWN}>") is None
    assert S.recipient_refusal(None, to=OWN) == S.NO_MAILBOX_WORDS
    assert S.recipient_refusal("", to="") == S.NO_MAILBOX_WORDS


def test_a_mailbox_that_is_not_the_querys_own_is_refused(tmp_path, google):
    _query(tmp_path)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO gmail_mailboxes(id,owner_user_id,email,last_history_id,connection_state,connected_at,updated_at,granted_scopes)"
            " VALUES ('mb2','u1','second@example.com','h','active','x','x',?)", (f"{READ} {SEND}",))  # fmt: skip
    assert _refused(mailbox_id="mb2")[0] == 409
    assert _refused(mailbox_id="mb2", to="second@example.com")[0] == 409
    assert _refused(to="second@example.com")[1] == S.OTHER_ADDRESS_WORDS
    _nothing(google)


def test_the_eml_builder_cannot_be_asked_for_another_address(tmp_path):
    _query(tmp_path)
    item = technical_queries.get("q1", None, True, True)
    made = R.build(item, lambda _d: True)
    for bad in ({"to": CONTRACTOR}, {"to": OWN, "cc": OWN}, {"to": OWN, "bcc": OWN}):
        with pytest.raises(E.EmlRefused):
            E.build_test_copy(item, made, **bad)
    with pytest.raises(E.EmlRefused):  # and the download file is still for the original sender alone
        E.build(item, made, to=OWN)
    raw, _ = E.build(item, made)
    msg = email.message_from_bytes(raw, policy=policy.default)
    assert str(msg["To"]) == CONTRACTOR and msg["Subject"] == "Re: TQ-0903 pump seal plan" and msg["X-Not-Sent-By-App"] == "yes"


def _raw(to=OWN, subject="[TEST] Re: TQ-0903", **headers) -> bytes:
    message = EmailMessage()
    message["To"], message["Subject"] = to, subject
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    message.set_content("COMPANY accepts the invented plan.")
    return message.as_bytes()


@pytest.mark.parametrize(
    "raw",
    [
        _raw(to=CONTRACTOR),
        _raw(to=f"{OWN}, {CONTRACTOR}"),
        _raw(Cc=CONTRACTOR),
        _raw(Bcc=CONTRACTOR),
        _raw(Reply_To=CONTRACTOR),
        _raw(Resent_To=CONTRACTOR),
        _raw(subject="Re: TQ-0903"),
        _raw(subject="[Test] pump"),
        f"To: {OWN}\r\nTo: {CONTRACTOR}\r\nSubject: [TEST] Re: x\r\n\r\nx".encode(),
        b"Subject: [TEST] Re: x\r\n\r\nx",
        f"To: desk: {OWN}, {CONTRACTOR};\r\nSubject: [TEST] Re: x\r\n\r\nx".encode(),
        b"",
    ],
)
def test_the_bytes_are_read_back_and_any_other_address_is_never_sent(google, raw):
    with pytest.raises(S.NotSent):
        S.check_bytes(raw, OWN)
    with pytest.raises(S.NotSent):
        GmailApiClient("invented-token", transport=google).send_raw(raw)
    assert google.sent == []


def test_a_token_of_another_account_sends_nothing(tmp_path, google):
    _query(tmp_path)
    google.address = "other.account@example.com"
    got = _press()
    assert got["sent"] is False and got["state"] == "failed" and google.sent == []
    assert [r["state"] for r in _rows()] == ["failed"]


# ---------------------------------------------------------------------------------------- the one stored test address

TESTER = "tester@example.org"
ADMIN = access.AccessScope("u1", frozenset(), capabilities=frozenset({"admin"}))


def _set(address=TESTER, scope=ADMIN, ticked=True):
    return api.put_test_address(api.TestAddressIn(address=address, not_contractor=ticked), scope)


def _not_set(address, scope=ADMIN) -> tuple[int, str]:
    with pytest.raises(HTTPException) as got:
        _set(address, scope, ticked=False)
    return got.value.status_code, got.value.detail["message"]


def test_with_no_test_address_only_the_own_mailbox_is_accepted(tmp_path, google):
    _query(tmp_path)
    assert api.get_test_address(ADMIN) == {"address": None, "set_by": None, "set_at": None, "not_contractor": False, "problem": None}
    assert S.test_address() is None and _screen()["test_to"] is None
    assert _refused(to=TESTER) == (409, S.OTHER_ADDRESS_WORDS)
    _nothing(google)
    assert _press()["sent"] is True


def test_a_reply_goes_to_the_set_test_address_alone_and_no_log_or_history_row_names_it(tmp_path, google, caplog):
    _query(tmp_path)
    with caplog.at_level(logging.DEBUG):
        done = _set()
        assert done["address"] == TESTER and done["set_by"] == "u1" and done["set_at"] and done["problem"] is None
        assert _screen()["to"] == OWN and _screen()["test_to"] == TESTER
        assert _press(to=TESTER.upper())["sent"] is True
    msg = email.message_from_bytes(google.sent[0], policy=policy.default)
    assert msg.get_all("To") == [TESTER] and msg["Cc"] is None and msg["Bcc"] is None and msg["Subject"].startswith("[TEST] Re:")
    assert json.loads(_rows()[0]["to_addresses"]) == [TESTER]
    with db.connect() as conn:
        history = [str(tuple(r)) for r in conn.execute("SELECT * FROM query_events")]
        audit = [str(tuple(r)) for r in conn.execute("SELECT * FROM audit_events")]
        assert conn.execute("SELECT status FROM technical_queries WHERE id='q1'").fetchone()[0] == "approved"
    assert any("recipients=1 (test address)" in r for r in history)
    assert any("technical_query_test_address_set" in r and "u1" in r for r in audit)
    for text in (caplog.text, *history, *audit):
        assert "example.org" not in text and "tester" not in text


@pytest.mark.parametrize(
    "extra",
    [
        {"to": CONTRACTOR},
        {"to": "tester+x@example.org"},
        {"to": "other@example.org"},
        {"to": [OWN, TESTER]},
        {"to": f"{TESTER}, {OWN}"},
        {"to": TESTER, "cc": OWN},
        {"to": TESTER, "bcc": [TESTER]},
        {"to": OWN, "cc": TESTER},
    ],
)
def test_every_other_recipient_stays_refused_with_a_test_address_set(tmp_path, google, extra):
    _query(tmp_path)
    _set()
    assert _refused(**extra)[1] in (S.OTHER_ADDRESS_WORDS, S.NO_COPY_WORDS)
    _nothing(google)


def test_a_cleared_or_changed_address_is_refused(tmp_path, google):
    _query(tmp_path)
    _set()
    _set("second@example.org")  # changed after the page showed the first
    assert _refused(to=TESTER) == (409, S.OTHER_ADDRESS_WORDS)
    assert _set(None)["address"] is None
    assert _refused(to="second@example.org") == (409, S.OTHER_ADDRESS_WORDS)
    _nothing(google)
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM query_test_address").fetchone()[0] == 1
        assert conn.execute("SELECT action FROM audit_events ORDER BY id DESC LIMIT 1").fetchone()[0] == "technical_query_test_address_cleared"


def test_an_address_cleared_while_the_press_is_going_sends_nothing(tmp_path, google, monkeypatch):
    _query(tmp_path)
    _set()

    def late(_id):
        S.set_test_address(None, "u1")
        return GmailApiClient("invented-token", transport=google)

    monkeypatch.setattr(S, "_gmail", late)
    got = _press(to=TESTER)
    assert got["state"] == "failed" and google.sent == []


def test_a_token_of_another_account_sends_nothing_to_the_test_address(tmp_path, google):
    _query(tmp_path)
    _set()
    google.address = "other.account@example.com"
    assert _press(to=TESTER)["state"] == "failed" and google.sent == []


def test_the_client_accepts_only_the_test_address_it_is_given(tmp_path, google):
    _query(tmp_path)
    _set()
    client = GmailApiClient("invented-token", transport=google)
    for given in ({}, {"test_address": TESTER}, {"mailbox_address": OWN, "test_address": "other@example.org"}):
        with pytest.raises(S.NotSent):
            client.send_raw(_raw(to=TESTER), **given)
    for bad in (_raw(to=CONTRACTOR), _raw(to=f"{OWN}, {TESTER}"), _raw(to=TESTER, Cc=OWN), _raw(to=TESTER, Bcc=OWN), _raw(to=TESTER, subject="Re: x")):
        with pytest.raises(S.NotSent):
            client.send_raw(bad, mailbox_address=OWN, test_address=TESTER)
    assert google.sent == []
    client.send_raw(_raw(to=TESTER), mailbox_address=OWN, test_address=TESTER)
    assert len(google.sent) == 1


def test_an_address_cleared_while_google_says_who_it_is_sends_nothing(tmp_path, google, monkeypatch):
    _query(tmp_path)
    _set()
    real = GmailApiClient.profile

    def profile(self):
        answer = real(self)
        S.set_test_address(None, "u1")
        return answer

    monkeypatch.setattr(GmailApiClient, "profile", profile)
    assert _press(to=TESTER)["state"] == "failed"
    assert google.sent == []


def test_an_approval_taken_back_while_the_press_is_going_sends_nothing(tmp_path, google, monkeypatch):
    _query(tmp_path)
    real = S._register

    def register(*a, **kw):
        done = real(*a, **kw)
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET status='drafting' WHERE id='q1'")
        return done

    monkeypatch.setattr(S, "_register", register)
    assert _press()["state"] == "failed"
    assert google.sent == []


@pytest.mark.parametrize("seen, asked", [("Sam <s.ample@gmail.com>", "sample+x@gmail.com"), ("sample@outlook.com", "Sample+x@outlook.com"), ("sample@icloud.com", "sample@me.com")])
def test_an_address_seen_in_a_query_email_is_never_used_whatever_was_ticked(tmp_path, google, seen, asked):
    _query(tmp_path)
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET cc_addresses=?", (json.dumps([seen]),))
    assert _not_set(asked) == (409, S.SEEN_WORDS)
    with pytest.raises(HTTPException) as refused:  # the tick never lets an address through that a query email holds
        api.put_test_address(api.TestAddressIn(address=asked, not_contractor=True), ADMIN)
    assert refused.value.status_code == 409 and refused.value.detail["message"] == S.SEEN_WORDS and S.test_address() is None
    api.put_test_address(api.TestAddressIn(address="sample.unseen@gmail.com", not_contractor=True), ADMIN)
    with db.connect() as conn:
        audit = [str(tuple(r)) for r in conn.execute("SELECT * FROM audit_events")]
    assert any("not a contractor" in r for r in audit) and not any("sample" in r for r in audit)


@pytest.mark.parametrize("seen, asked, words", [("From: Bob <bob@builder-invented.test>", "bob@builder-invented.test", "QUERY_DOMAIN_WORDS"), ("Regards, bob.private@gmail.com", "bobprivate@gmail.com", "SEEN_WORDS"),
                                                ("'bob@gmail.com'", "bob@gmail.com", "SEEN_WORDS"), ("bob@protonmail.com", "bob@proton.me", "SEEN_WORDS"),
                                                ("Write to bob@gmail.com.Regards", "bob@gmail.com", "SEEN_WORDS"), ("bob@builder-invented.test.Regards", "bob@builder-invented.test", "QUERY_DOMAIN_WORDS"),
                                                ("_bob@gmail.com_", "bob@gmail.com", "SEEN_WORDS"), ("mailto:bob%40gmail.com", "bob@gmail.com", "SEEN_WORDS"),
                                                ("bob@gmail.com-055 123", "bob@gmail.com", "SEEN_WORDS"), ("bob@gmail.com2", "bob@gmail.com", "SEEN_WORDS"),
                                                ("\u0628\u0631\u064a\u062fbob@gmail.com", "bob@gmail.com", "SEEN_WORDS"), ("bob@gmail.comTel", "bob@gmail.com", "SEEN_WORDS"),
                                                ("Email-bob@gmail.com", "bob@gmail.com", "SEEN_WORDS"), ("Email\u200bb.ob+x@gmail.com", "bob@gmail.com", "SEEN_WORDS"),
                                                ("%3Cbob%40gmail.com%3E", "bob@gmail.com", "SEEN_WORDS"), ("bob @\u00a0gmail.com", "bob@gmail.com", "SEEN_WORDS"),
                                                ("bob(at)gmail.com", "bob@gmail.com", "SEEN_WORDS"), ("+bob@gmail.com", "bob@gmail.com", "SEEN_WORDS"),
                                                *((a, a, "SEEN_WORDS") for a in ("bob_+x@yahoo.com", "bob_+x@gmail.com", "bob.+x@icloud.com", "a%2bb@yahoo.com")),
                                                ("bob-+x@outlook.com", "bob-+y@outlook.com", "SEEN_WORDS"),
                                                ("+966551234567\u202cbob_+x@yahoo.com", "bob_+x@yahoo.com", "SEEN_WORDS"), ("bob\u202c@gmail.com", "bob@gmail.com", "SEEN_WORDS"), ("bob%2Bx@gmail.com", "bob@gmail.com", "SEEN_WORDS"),
                                                ("Tel +966551234567b.ob+x@gmail.com", "bob@gmail.com", "SEEN_WORDS"), ("*bob*@gmail.com", "bob@gmail.com", "SEEN_WORDS"),
                                                ("ann@x-co.test-Mobile: 055", "bob@x-co.test", "QUERY_DOMAIN_WORDS"), ("ann@mail.x-co.test", "bob@x-co.test", "QUERY_DOMAIN_WORDS"),
                                                ("ann@x-co.test", "bob@mail.x-co.test", "QUERY_DOMAIN_WORDS")])  # fmt: skip
def test_an_address_in_the_text_of_a_query_email_is_never_used_at_saving_or_at_sending(tmp_path, google, seen, asked, words):
    _query(tmp_path)
    api.put_test_address(api.TestAddressIn(address=asked, not_contractor=True), ADMIN)
    assert S.test_address() == asked
    for place in ("subject", "body"):  # a forwarded query arrives later
        with db.connect() as conn:
            conn.execute("UPDATE query_messages SET subject='s', body='b'")
        assert S.test_address() == asked
        with db.connect() as conn:
            conn.execute(f"UPDATE query_messages SET {place}=?", (f"Forwarded.\n{seen}\nPlease answer.",))
        assert S.test_address() is None
    assert S.test_address() is None and google.sent == []
    with pytest.raises(HTTPException) as refused:
        api.put_test_address(api.TestAddressIn(address=asked, not_contractor=True), ADMIN)
    assert refused.value.detail["message"] == getattr(S, words)


def test_a_public_address_needs_the_administrators_word_and_a_listed_contractor_is_always_refused(tmp_path, google):
    _query(tmp_path)
    for address in ("never.seen@gmail.com", "c@aol.com", "c@yahoo.co.uk", "c@pm.me", "c@unseen-company.test"):
        assert _not_set(address) == (409, S.TICK_WORDS)
    with db.connect() as conn:
        for n, (kind, value) in enumerate((("address", "bob@gmail.com"), ("domain", "bobco.test"), ("address", "bob@acme-valves.test"), ("domain", "sub.bigco.test"),
                                              ("address", "Al <al@one.test>"), ("domain", "two.test."), ("domain", "https://three.test/x"),
                                              ("address", "a@gmail.com; b@four.test, c@five.test"))):
            conn.execute("INSERT INTO query_routing_rules(id,match_type,match_value,contractor_name,created_at) VALUES (?,?,?,'Bobco','t')", (f"r{n}", kind, value))
    for address in ("b.ob@gmail.com", "bob@bobco.test", "bob@mail.bobco.test", "sue@acme-valves.test", "sue@mail.acme-valves.test", "x@bigco.test", "al@one.test", "x@two.test", "x@three.test", "a@gmail.com", "x@four.test", "c@five.test"):
        with pytest.raises(S.SendRefused, match="contractor in the app's own list"):
            S.set_test_address(address, "u1", True)


def test_a_contractor_listed_after_the_address_was_set_stops_it_even_during_the_press(tmp_path, google, monkeypatch):
    _query(tmp_path)
    _set()
    real = GmailApiClient.profile

    def profile(self):
        with db.connect() as conn:
            conn.execute("INSERT INTO query_routing_rules(id,match_type,match_value,contractor_name,created_at) VALUES ('r','address',?,'C','t')",
                         ("colleague@" + TESTER.partition("@")[2],))  # fmt: skip
        return real(self)

    monkeypatch.setattr(GmailApiClient, "profile", profile)
    assert _press(to=TESTER)["state"] == "failed" and google.sent == [] and S.test_address() is None


@pytest.mark.parametrize("change", ["approval", "switch"])
def test_an_approval_or_the_switch_taken_back_while_google_answers_sends_nothing(tmp_path, google, monkeypatch, change):
    _query(tmp_path)
    real = GmailApiClient.profile

    def profile(self):
        answer = real(self)
        if change == "switch":
            monkeypatch.setattr(settings, "technical_query_test_send_enabled", False)
        else:
            with db.connect() as conn:
                conn.execute("UPDATE technical_queries SET status='drafting' WHERE id='q1'")
        return answer

    monkeypatch.setattr(GmailApiClient, "profile", profile)
    assert _press()["state"] == "failed" and google.sent == []


def test_an_address_that_turns_up_in_a_later_query_email_stops_being_used(tmp_path, google):
    _query(tmp_path)
    api.put_test_address(api.TestAddressIn(address="sample@gmail.com", not_contractor=True), ADMIN)
    assert S.test_address() == "sample@gmail.com"
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET from_address='sample@gmail.com'")
    assert S.test_address() is None and api.get_test_address(ADMIN)["problem"] == S.SEEN_WORDS


def test_the_once_only_rule_counts_for_each_address(tmp_path, google):
    _query(tmp_path)
    _set()
    assert _press(to=TESTER)["sent"] is True
    assert "another reply" in _refused(to=OWN)[1]  # the same key for the other address
    assert _press(to=OWN, idempotency_key="press-0002")["sent"] is True  # another address: no confirmation needed
    assert "already sent" in _refused(to=TESTER, idempotency_key="press-0003")[1]
    assert _press(to=TESTER, idempotency_key="press-0003", send_again=True)["sent"] is True
    assert len(google.sent) == 3
    shown = _screen()
    assert shown["last"]["state"] == "sent" and shown["test_last"]["send_id"] != shown["last"]["send_id"]


def test_only_an_administrator_may_see_or_set_it_and_only_with_the_switch_on(tmp_path, monkeypatch):
    _query(tmp_path)
    reviewer = access.AccessScope("u1", frozenset(), capabilities=frozenset({"technical_query_reviewer"}))
    for scope in (reviewer, access.AccessScope("u1", frozenset()), access.AccessScope(None, frozenset(), unrestricted=True)):
        assert _not_set(TESTER, scope)[0] == 403
        with pytest.raises(HTTPException):
            api.get_test_address(scope)
    _set()
    monkeypatch.setattr(settings, "technical_query_test_send_enabled", False)
    assert _not_set("second@example.org") == (409, S.SWITCH_OFF_WORDS)
    assert _set("")["address"] is None  # clearing is always possible


@pytest.mark.parametrize(
    "bad", ["tester", "Tester <tester@example.org>", f"{TESTER}, x@example.org", f"{TESTER}\r\nBcc: x@example.org", "a b@example.org", "a@example..org", "a:b@example.org"]
)
def test_only_one_plain_address_can_be_set(tmp_path, bad):
    _query(tmp_path)
    assert _not_set(bad) == (422, S.BAD_ADDRESS_WORDS)


@pytest.mark.parametrize("where", ["from_address", "to_addresses", "cc_addresses"])
def test_an_address_on_a_domain_of_the_query_emails_is_refused(tmp_path, google, where):
    _query(tmp_path)
    assert _not_set("someone.else@example.com") == (409, S.QUERY_DOMAIN_WORDS)
    assert _not_set("x@mail.EXAMPLE.com") == (409, S.QUERY_DOMAIN_WORDS)
    _set()
    value = "Bea <bea@site.example.org>" if where == "from_address" else json.dumps(["Bea <bea@site.example.org>"])
    with db.connect() as conn:
        conn.execute(f"UPDATE query_messages SET {where}=? WHERE query_id='q1'", (value,))
    assert _not_set("second@example.org") == (409, S.QUERY_DOMAIN_WORDS)
    # the address set before that email came is not used either, and the administrator sees why
    assert S.test_address() is None and api.get_test_address(ADMIN)["problem"] == S.QUERY_DOMAIN_WORDS


def test_a_public_mail_service_is_not_a_contractors_domain(tmp_path):
    _query(tmp_path)
    public = "gmail" + ".com"
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET cc_addresses=? WHERE query_id='q1'", (json.dumps([f"invented.one@{public}"]),))
    assert S.domain_refusal(f"invented.two@{public}") is None


# ------------------------------------------------------------------------------------------- what may be sent, and by whom


@pytest.mark.parametrize("kw", [{"status": "awaiting_review"}, {"status": "approved", "decided": False}])
def test_a_reply_that_is_not_approved_is_refused(tmp_path, google, kw):
    _query(tmp_path, **kw)
    assert _refused() == (409, S.NOT_APPROVED_WORDS)
    assert _screen()["why_not"] == S.NOT_APPROVED_WORDS
    _nothing(google)


def test_an_older_version_than_the_approved_one_is_refused(tmp_path, google):
    _query(tmp_path)
    assert _refused(draft_id="d-older") == (409, S.OLD_VERSION_WORDS)
    _nothing(google)


def test_only_a_reviewer_or_the_assigned_engineer_who_may_open_the_query(tmp_path, google):
    _query(tmp_path)

    def scope(user, *caps):
        return access.AccessScope(user, frozenset({"lib-1", "form-q1"}), capabilities=frozenset(caps))

    assert _refused(scope("u1")) == (403, S.NOT_PERMITTED_WORDS)
    shown = _screen(scope("u1"))
    assert shown["ready"] is False and shown["to"] is None and shown["last"] is None
    with pytest.raises(HTTPException) as hidden:
        _press(scope("u9", "technical_query_reviewer"))
    assert hidden.value.status_code == 404
    _nothing(google)
    assert _press(scope("u1", "technical_query_reviewer"))["sent"] is True


@pytest.mark.parametrize("scopes", [None, "", READ, "https://mail.example.com/other"])
def test_without_googles_send_permission_nothing_is_sent_and_the_screen_offers_it(tmp_path, google, scopes):
    _query(tmp_path, scopes=scopes)
    assert _refused() == (409, S.NO_PERMISSION_WORDS)
    shown = _screen()
    assert shown["needs_permission"] and shown["can_grant"] and not shown["ready"] and shown["to"] == OWN
    _nothing(google)


def test_a_disconnected_mailbox_is_refused(tmp_path, google):
    _query(tmp_path, state="revoked")
    assert _refused() == (409, S.NO_MAILBOX_WORDS)
    _nothing(google)


# ---------------------------------------------------------------------------------------------------------- the happy path


def test_the_approved_reply_goes_to_the_own_mailbox_with_the_form_and_the_test_subject(tmp_path, google, caplog):
    _query(tmp_path)
    shown = _screen()
    assert shown == {
        "ready": True, "why_not": None, "to": OWN, "subject": "[TEST] Re: TQ-0903 pump seal plan", "attachment": "QN-0903 form.docx",
        "mailbox_id": "mb", "draft_id": "d-q1", "needs_permission": False, "can_grant": False, "last": None,
        "test_to": None, "test_last": None, "can_set_test_address": True,
    }  # fmt: skip
    with caplog.at_level(logging.DEBUG):
        got = _press(to=OWN.upper())
    assert got["sent"] is True and got["state"] == "sent" and got["provider_message_id"] == "sent-1" and got["at"]
    assert len(google.sent) == 1 and "threadId" not in google.requests[-1][2]["json"]
    msg = email.message_from_bytes(google.sent[0], policy=policy.default)
    assert [str(t) for t in msg.get_all("To")] == [OWN] and msg["Subject"] == shown["subject"]
    assert rulings._TEST_SUBJECT.search(msg["Subject"])
    for name in ("Cc", "Bcc", "From", "Reply-To", "In-Reply-To", "References", "X-Not-Sent-By-App", "X-Unsent"):
        assert msg[name] is None, name
    assert CONTRACTOR.encode() not in google.sent[0].split(b"\n\n", 1)[0]
    assert "COMPANY accepts the proposed seal flush plan 53B." in msg.get_body(preferencelist=("plain",)).get_content()
    attached = list(msg.iter_attachments())
    item = technical_queries.get("q1", None, True, True)
    assert len(attached) == 1 and attached[0].get_content() == Path(R.build(item, lambda _d: True)["path"]).read_bytes()
    row = _rows()[0]
    assert (row["state"], row["is_test"], row["provider_message_id"], json.loads(row["to_addresses"]), row["cc_addresses"]) == (
        "sent", 1, "sent-1", [OWN], "[]")  # fmt: skip
    with db.connect() as conn:
        detail = conn.execute("SELECT detail FROM query_events WHERE event=?", (S.AUDIT_EVENT,)).fetchone()[0]
        assert conn.execute("SELECT status FROM technical_queries WHERE id='q1'").fetchone()[0] == "approved"  # nobody was answered
    for text in (detail, caplog.text):
        assert "example.com" not in text and "pump seal" not in text and "COMPANY accepts" not in text
    assert "draft=d-q1" in detail and "recipients=1" in detail and "outcome=sent" in detail
    assert _screen()["last"]["state"] == "sent"


def test_the_row_is_written_before_google_is_called(tmp_path, google, monkeypatch):
    _query(tmp_path)
    seen = []
    monkeypatch.setattr(S, "_call", lambda *_a: (seen.extend(r["state"] for r in _rows()), ("sent", "m", None))[1])
    _press()
    assert seen == ["sending"]


# ------------------------------------------------------------------------------------------------------------------- once


def test_the_same_press_twice_sends_once_and_a_new_press_needs_a_confirmation(tmp_path, google):
    _query(tmp_path)
    first, again = _press(), _press()
    assert again["sent"] is True and again["provider_message_id"] == first["provider_message_id"]
    assert len(google.sent) == 1 and len(_rows()) == 1
    code, words = _refused(idempotency_key="press-0002")
    assert code == 409 and "already sent" in words and len(google.sent) == 1
    assert _press(idempotency_key="press-0002", send_again=True)["sent"] is True
    assert len(google.sent) == 2


def test_a_press_while_the_first_is_still_going_is_refused_even_when_confirmed(tmp_path, google):
    _query(tmp_path)
    assert S._register("q1", "d-q1", OWN, "press-0001", False)[0]
    assert _refused(idempotency_key="press-0002", send_again=True) == (409, S.BUSY_WORDS)
    assert google.requests == []


def test_a_press_that_never_finished_reads_as_not_known(tmp_path, google):
    _query(tmp_path)
    S._register("q1", "d-q1", OWN, "press-0001", False)
    with db.connect() as conn:
        conn.execute("UPDATE query_sends SET created_at='2026-01-02T00:00:00Z'")
    assert _screen()["last"]["state"] == "uncertain"
    assert S.UNCERTAIN_WORDS in _refused(idempotency_key="press-0002")[1]
    assert _press(idempotency_key="press-0002", send_again=True)["sent"] is True


def test_a_key_used_for_another_reply_is_refused(tmp_path, google):
    _query(tmp_path)
    S._register("q1", "d-q1", OWN, "press-0001", False)
    with pytest.raises(S.SendRefused, match="another reply"):
        S._register("q1", "d-other", OWN, "press-0001", True)


# ------------------------------------------------------------------------------------------------------------ Google fails


@pytest.mark.parametrize(
    ("answer", "state"),
    [
        ((400, {"error": {}}), "failed"),
        ((413, {}), "failed"),
        ((429, {}), "failed"),
        ((500, {}), "uncertain"),
        ((200, {}), "uncertain"),
        (httpx.ConnectError("invented"), "failed"),
        (httpx.ReadTimeout("invented"), "uncertain"),
        (httpx.RemoteProtocolError("invented"), "uncertain"),
    ],
)
def test_a_failure_is_failed_only_when_nothing_can_have_left(tmp_path, google, answer, state):
    _query(tmp_path)
    google.answer = answer
    got = _press()
    assert got["sent"] is False and got["state"] == state and got["provider_message_id"] is None
    assert [r["state"] for r in _rows()] == [state]
    assert len(google.requests) == 2  # the address check and one send: never a retry
    google.answer = None
    if state == "failed":  # nothing left: trying again needs no confirmation
        assert "Nothing was sent" in got["words"] and _press(idempotency_key="press-0002")["sent"]
    else:
        assert got["words"] == S.UNCERTAIN_WORDS and _refused(idempotency_key="press-0002")[0] == 409


def test_google_saying_the_permission_is_gone_offers_it_again_and_keeps_reading(tmp_path, google):
    _query(tmp_path)
    google.answer = (403, {"error": {"errors": [{"reason": "insufficientPermissions"}], "message": "invented"}})
    assert _press()["state"] == "failed"
    assert _screen()["needs_permission"] is True
    with db.connect() as conn:
        box = conn.execute("SELECT granted_scopes,connection_state FROM gmail_mailboxes WHERE id='mb'").fetchone()
    assert tuple(box) == (READ, "active")


def test_no_access_token_is_a_failure_with_nothing_sent(tmp_path, monkeypatch):
    _query(tmp_path)

    def gone(_id):
        raise gmail_auth.GrantWithdrawn("invented")

    monkeypatch.setattr(gmail_auth, "access_token", gone)
    got = _press()
    assert got["state"] == "failed" and "Connect it again" in got["words"]


def test_an_administrators_word_on_an_unknown_outcome_leaves_the_query_status(tmp_path, google):
    _query(tmp_path)
    google.answer = httpx.ReadTimeout("invented")
    _press()
    item = technical_queries.reconcile_send("q1", _rows()[0]["id"], "sent", "m-7", "seen in the mailbox", "u1", True, True)
    assert item["status"] == "approved" and _rows()[0]["state"] == "sent"


def test_the_copy_read_back_from_the_mailbox_is_never_kept_as_a_reply_to_the_contractor():
    def mail(subject):
        return SimpleNamespace(label_ids=("L1",), from_address=f"Desk <{OWN}>", subject=subject)

    assert gmail_worker.skip_reason(mail("[TEST] Re: TQ-0903 pump seal plan"), "L1", OWN) == gmail_worker.TEST_COPY
    assert gmail_worker.skip_reason(mail("Re: TQ-0903 pump seal plan"), "L1", OWN) == gmail_worker.OWN_MAIL
    assert gmail_worker.skip_reason(mail("Re: TQ-0903 [TEST] Re: x"), "L1", OWN) == gmail_worker.OWN_MAIL


# ------------------------------------------------------------------------------------------------- Google's send permission


class Store:
    def __init__(self):
        self.saved = {}

    def save_refresh_token(self, mailbox_id, token):
        self.saved[mailbox_id] = token

    def delete_refresh_token(self, mailbox_id):
        self.saved.pop(mailbox_id, None)


@pytest.fixture
def oauth(monkeypatch):
    monkeypatch.setenv("GMAIL_CLIENT_ID", "invented-client")
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", "invented-client-value")
    monkeypatch.setenv("GMAIL_REDIRECT_URI", "http://127.0.0.1:8000/cb")


def _asked(url: str) -> dict[str, list[str]]:
    return parse_qs(urlparse(url).query)


def _return(url: str, *, address=OWN, scope=f"{READ} {SEND}", store=None):
    tokens = {"refresh_token": "new-invented", "access_token": "a", **({"scope": scope} if scope is not None else {})}
    return gmail_auth.complete(
        "code", _asked(url)["state"][0], exchange=lambda _d: tokens,
        profile=lambda _t: {"emailAddress": address, "historyId": "77"}, store=store)  # fmt: skip


def _box() -> dict:
    with db.connect() as conn:
        return dict(conn.execute("SELECT * FROM gmail_mailboxes WHERE id='mb'").fetchone())


def test_an_ordinary_connection_stays_read_only_with_the_switch_on(oauth):
    assert _asked(gmail_auth.start("u1"))["scope"] == [READ]
    store = Store()
    made = _return(gmail_auth.start("u1"), address="new.box@example.com", scope=READ, store=store)
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM gmail_mailboxes WHERE id=?", (made["mailbox_id"],)).fetchone()
    assert row["granted_scopes"] == READ and not gmail_auth.may_send(row)


def test_the_send_permission_is_asked_only_for_a_connected_mailbox_with_the_switch_on(tmp_path, oauth, monkeypatch):
    _query(tmp_path, scopes=READ)
    asked = _asked(gmail_auth.start("u1", "mb"))
    assert asked["scope"] == [f"{READ} {SEND}"] and asked["login_hint"] == [OWN]
    for user, box in (("u2", "mb"), ("u1", "missing")):
        with pytest.raises(ValueError):
            gmail_auth.start(user, box)
    monkeypatch.setattr(settings, "technical_query_test_send_enabled", False)
    with pytest.raises(technical_queries.FeatureOff):
        gmail_auth.start("u1", "mb")


def test_a_given_permission_is_stored_on_the_same_mailbox_and_nothing_else_changes(tmp_path, oauth):
    _query(tmp_path, scopes=READ)
    before, store = _box(), Store()
    _return(gmail_auth.start("u1", "mb"), store=store)
    after = _box()
    assert store.saved == {"mb": "new-invented"} and gmail_auth.may_send(after)
    for name in ("label_id", "last_history_id", "connection_state", "email", "owner_user_id"):
        assert after[name] == before[name]


@pytest.mark.parametrize(
    ("answer", "words"),
    [
        ({"address": "other.account@example.com"}, "different account"),
        ({"scope": READ}, "not given"),
        ({"scope": SEND}, "not given"),
        ({"scope": None}, "not given"),
    ],
)
def test_another_account_or_a_declined_permission_changes_nothing(tmp_path, oauth, answer, words):
    _query(tmp_path, scopes=READ)
    before, store = _box(), Store()
    with pytest.raises(ValueError, match=words):
        _return(gmail_auth.start("u1", "mb"), store=store, **answer)
    assert store.saved == {} and _box() == before


def test_the_switch_turned_off_before_the_return_changes_nothing(tmp_path, oauth, monkeypatch):
    _query(tmp_path, scopes=READ)
    url, before, store = gmail_auth.start("u1", "mb"), _box(), Store()
    monkeypatch.setattr(settings, "technical_query_test_send_enabled", False)
    with pytest.raises(technical_queries.FeatureOff):
        _return(url, store=store)
    assert store.saved == {} and _box() == before

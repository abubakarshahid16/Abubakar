"""The ready-to-send reply email file (.eml) of an approved technical query reply (owner order 14, 22 Dec 2026): To the ORIGINAL sender
only, no Cc/Bcc, refused unless approved, reviewer or assigned engineer only, an audit row, read back and compared, off by default.
Invented data only (TQ-90012, ABC, example.com); no mail is sent, no socket is opened, no model."""

from __future__ import annotations

import email
import re
from email import policy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import access, db
from app import technical_query_eml as E
from app import technical_query_return as R
from app.config import settings
from app.main import app

from .test_technical_queries import (
    temp_storage,  # noqa: F401 - the fixture is used by name
)
from .test_tq_return_document import FORM_A, docx
from .test_tq_return_document_routes import _seed
from .timing_guard import assert_linear

pytestmark = pytest.mark.usefixtures("temp_storage")
URL = "/api/technical-queries/q1/reply-email.eml"
SHOWN = "/api/technical-queries/q1/returned-document"


@pytest.fixture(autouse=True)
def _switch_on(monkeypatch):
    monkeypatch.setattr(settings, "tq_eml_export_enabled", True)


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


def _as(scope):
    app.dependency_overrides[access.current_scope] = lambda: scope


def _restricted(user_id, *caps):
    return access.AccessScope(
        user_id=user_id,
        allowed_document_ids=frozenset({"lib-1", "form-q1"}),
        unrestricted=False,
        capabilities=frozenset(caps),
    )


def _second_inbound(sender="Bob Other <bob@example.com>"):
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO query_messages(id,query_id,provider,provider_message_id,internet_message_id,from_address,to_addresses,cc_addresses,"
            "subject,body,received_at,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "m2-q1",
                "q1",
                "gmail",
                "p2-q1",
                "<second.90012@example.com>",
                sender,
                '["tq@company.test"]',
                "[]",
                "RE: TQ-90012 pump seal plan",
                "More words.",
                "2026-12-02T00:00:00Z",
                "2026-12-02T00:00:00Z",
            ),
        )


def _count_rows() -> int:
    with db.connect() as conn:
        return conn.execute(
            "SELECT count(*) FROM query_events WHERE event=?", (E.AUDIT_EVENT,)
        ).fetchone()[0]


# ------------------------------------------------------------------------------------------------------------- the switch


def test_off_by_default_and_when_off_nothing_is_offered(tmp_path, client, monkeypatch):
    assert type(settings).model_fields["tq_eml_export_enabled"].default is False
    _seed(tmp_path, form=docx(FORM_A))
    monkeypatch.setattr(settings, "tq_eml_export_enabled", False)
    assert client.get(URL).status_code == 404
    body = client.get(SHOWN).json()
    assert (
        body["email_enabled"] is False
        and body["email_ready"] is False
        and body["reply_text"] is None
    )


# ------------------------------------------------------------------------------------------------------------- the file


def test_to_is_the_original_sender_only_even_when_a_later_mail_came_from_someone_else(
    tmp_path, client
):
    _seed(tmp_path, form=docx(FORM_A))
    _second_inbound()
    got = client.get(URL)
    assert got.status_code == 200 and got.headers["content-type"].startswith(
        "message/rfc822"
    )
    msg = email.message_from_bytes(got.content, policy=policy.default)
    assert [str(x) for x in msg.get_all("To")] == ["ann@contractor.test"]
    for name in ("Cc", "Bcc", "Reply-To", "Resent-To", "From", "X-Draft"):
        assert msg[name] is None
    assert msg["Subject"] == "Re: TQ-90012 pump seal plan"
    assert msg["X-Not-Sent-By-App"] == "yes"
    shown = client.get(SHOWN).json()
    assert (
        shown["email_to"] == "ann@contractor.test"
        and shown["email_ready"]
        and shown["email_enabled"]
    )
    attached = list(msg.iter_attachments())
    assert (
        len(attached) == 1
        and attached[0].get_content() == client.get(SHOWN + "/file").content
    )
    assert (
        "COMPANY accepts the proposed seal flush plan 53B."
        in msg.get_body(preferencelist=("plain",)).get_content()
    )


def test_a_draft_reply_gets_a_plain_refusal(tmp_path, client):
    _seed(tmp_path, status="awaiting_review", form=docx(FORM_A))
    got = client.get(URL)
    assert got.status_code == 409 and E.NOT_APPROVED_WORDS in got.text
    assert client.get(SHOWN).json()["email_why_not"] == E.NOT_APPROVED_WORDS


def test_a_status_without_an_approving_decision_is_not_approved(tmp_path, client):
    _seed(tmp_path, status="approved", decided=False, form=docx(FORM_A))
    assert client.get(URL).status_code == 409


def test_every_download_writes_an_audit_row_without_text_or_address(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    assert client.get(URL).status_code == 200
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT detail FROM query_events WHERE query_id='q1' AND event=?",
            (E.AUDIT_EVENT,),
        ).fetchall()
    assert len(rows) == 1
    detail = rows[0]["detail"]
    assert (
        "draft=d-q1" in detail
        and "paragraphs=" in detail
        and "not sent by the app" in detail
    )
    assert "contractor.test" not in detail and "COMPANY accepts" not in detail
    client.get(URL)
    assert _count_rows() == 2
    assert client.get(SHOWN).status_code == 200  # a view writes no row
    assert _count_rows() == 2


def test_a_refused_download_writes_no_audit_row(tmp_path, client):
    _seed(tmp_path, status="awaiting_review", form=docx(FORM_A))
    client.get(URL)
    assert _count_rows() == 0


# ------------------------------------------------------------------------------------------------------------- permission


def test_the_owner_alone_is_not_enough_but_a_reviewer_or_the_assigned_engineer_may(
    tmp_path, client
):
    _seed(tmp_path, form=docx(FORM_A))
    _as(_restricted("u1"))  # the query's owner, no reviewer capability, not assigned
    refused = client.get(URL)
    assert refused.status_code == 403 and E.NOT_PERMITTED_WORDS in refused.text
    shown = client.get(SHOWN).json()
    assert (
        shown["email_ready"] is False
        and shown["email_why_not"] == E.NOT_PERMITTED_WORDS
        and shown["reply_text"] is None
    )
    assert _count_rows() == 0
    _as(_restricted("u1", "technical_query_reviewer"))
    assert client.get(URL).status_code == 200
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET assignee_user_id='u1' WHERE id='q1'")
    _as(_restricted("u1"))
    assert client.get(URL).status_code == 200


def test_someone_who_cannot_open_the_query_gets_nothing(tmp_path, client):
    _seed(tmp_path, form=docx(FORM_A))
    _as(
        _restricted("u9", "technical_query_reviewer")
    )  # a reviewer, but neither owner nor assignee nor administrator
    assert client.get(URL).status_code == 404


# ------------------------------------------------------------------------------------------------------------- the builder


def _made(tmp_path, **kw):
    from app import technical_queries

    _seed(tmp_path, form=docx(FORM_A), **kw)
    item = technical_queries.get("q1", None, True, True)
    return item, R.build(item, lambda _d: True)


@pytest.mark.parametrize(
    "extra",
    [
        {"cc": ["x@example.com"]},
        {"bcc": "x@example.com"},
        {"other": ["x@example.com"]},
        {"to": "bob@example.com"},
        {"to": "ann@contractor.test, bob@example.com"},
    ],
)
def test_any_other_recipient_is_refused_in_code(tmp_path, extra):
    item, made = _made(tmp_path)
    with pytest.raises(E.EmlRefused):
        E.build(item, made, **extra)


def test_the_exact_sender_passed_in_is_accepted_and_nothing_else_is_added(tmp_path):
    item, made = _made(tmp_path)
    raw, info = E.build(item, made, to="ANN@contractor.test")
    msg = email.message_from_bytes(raw, policy=policy.default)
    assert [str(x) for x in msg.get_all("To")] == ["ann@contractor.test"] and info[
        "to"
    ] == "ann@contractor.test"


def test_a_draft_labelled_file_carries_the_x_draft_header_and_the_words(tmp_path):
    item, made = _made(tmp_path)
    raw, info = E.build(item, {**made, "label": R.DRAFT_LABEL})
    msg = email.message_from_bytes(raw, policy=policy.default)
    assert msg["X-Draft"] == "yes" and info["draft"] is True
    assert (
        msg.get_body(preferencelist=("plain",)).get_content().startswith(R.DRAFT_LABEL)
    )


def test_a_not_approved_result_is_refused_even_if_asked_directly(tmp_path):
    item, made = _made(tmp_path)
    with pytest.raises(E.EmlRefused):
        E.build(item, {**made, "approved": False})


def test_header_injection_in_the_subject_or_the_filename_adds_no_header(tmp_path):
    item, made = _made(tmp_path)
    item["messages"][0]["subject"] = (
        "TQ-90012\r\nBcc: evil@example.com\nX-Injected: 1\u2028Cc: e@example.com\x00\x1f"
    )
    made = {**made, "filename": 'form"\r\nBcc: evil@example.com.docx'}
    raw, _info = E.build(item, made)
    head = raw.split(b"\n\n", 1)[0]
    assert (
        b"\nBcc:" not in head and b"\nX-Injected:" not in head and b"\nCc:" not in head
    )
    msg = email.message_from_bytes(raw, policy=policy.default)
    assert msg["Bcc"] is None and msg["Cc"] is None and msg["X-Injected"] is None
    assert str(msg["Subject"]).startswith("Re: TQ-90012")


@pytest.mark.parametrize(
    "sender",
    [
        "ann@example.com\r\nBcc: e@example.com",
        "a@example.com, b@example.com",
        "",
        "ann@example.com\u2028x@example.com",
    ],
)
def test_a_sender_with_line_breaks_or_a_second_address_makes_no_file(tmp_path, sender):
    item, made = _made(tmp_path, sender=sender)
    with pytest.raises(E.EmlRefused, match="original sender's address"):
        E.build(item, made)


@pytest.mark.parametrize("sender", ["", "ann@example.com, bob@example.com"])
def test_no_single_sender_address_shows_only_the_sentence_and_no_button(
    tmp_path, client, sender
):
    _seed(tmp_path, form=docx(FORM_A), sender=sender)
    shown = client.get(SHOWN).json()
    assert (
        shown["email_ready"] is False
        and shown["email_why_not"] == E.NO_SENDER_WORDS
        and shown["reply_text"] is None
    )
    assert shown["email_caution"] is None and E.NO_SENDER_WORDS[0].isupper()
    assert client.get(URL).status_code == 409


def test_the_caution_for_a_no_reply_address_or_a_later_mail_from_someone_else(
    tmp_path, client
):
    _seed(tmp_path, form=docx(FORM_A))
    assert client.get(SHOWN).json()["email_caution"] is None
    _second_inbound()
    assert client.get(SHOWN).json()["email_caution"] == E.CAUTION_OTHER_SENDER
    with db.connect() as conn:
        conn.execute(
            "UPDATE query_messages SET from_address='noreply@example.com' WHERE id='m-q1'"
        )
    assert client.get(SHOWN).json()["email_caution"] == E.CAUTION_NO_REPLY


def test_encoded_word_markers_are_taken_out_of_the_copied_subject(tmp_path):
    item, made = _made(tmp_path)
    item["messages"][0]["subject"] = "=?utf-8?b?RXZpbA==?= TQ-90012"
    raw, _ = E.build(item, made)
    assert b"=?" not in raw.split(b"\n\n", 1)[0]


def test_the_regexes_stay_linear_on_50000_spaces(tmp_path):
    item, made = _made(tmp_path)
    def first(n):
        item["messages"][0]["subject"] = " " * n + "TQ-90012"
        return E.build(item, made)[0]

    def second(n):
        sender = item["messages"][0]["from_address"]  # a run leaves the address as it found it, so a repeat run builds again
        item["messages"][0]["subject"] = "Re:" + " " * n + "Re:" + " " * n + "x"
        E.build(item, made)
        item["messages"][0]["from_address"] = "ann@contractor.test" + " " * n
        E.original_sender(item)
        item["messages"][0]["from_address"] = " " * n
        E.original_sender(item)
        item["messages"][0]["from_address"] = sender

    assert_linear(first, 5_000, 50_000, "subject", runs=2)
    raw = first(50_000)
    assert_linear(second, 5_000, 50_000, "re and sender", runs=2)
    assert email.message_from_bytes(raw, policy=policy.default)["Subject"].startswith(
        "Re:"
    )


# ------------------------------------------------------------------------------------------------------------- completeness


def test_the_read_back_refuses_a_file_that_differs_from_what_went_in(tmp_path):
    item, made = _made(tmp_path)
    raw, _ = E.build(item, made)
    paras = made["paras"]
    data = Path(made["path"]).read_bytes()
    ok = {
        "sender": "ann@contractor.test",
        "paras": paras,
        "attachment": data,
        "filename": R._header(made["filename"], 120),
        "draft": False,
    }
    assert E.verify(raw, **ok)["paragraphs"] == len(
        [p for p in paras if p.text().strip()]
    )
    with pytest.raises(E.EmlRefused, match="attached document differs"):
        E.verify(raw, **{**ok, "attachment": data + b"x"})
    extra = R.Para(runs=[("A sentence that is not in the body.", False, False)])
    with pytest.raises(E.EmlRefused, match="missing from the email body"):
        E.verify(raw, **{**ok, "paras": [*paras, extra]})
    with pytest.raises(E.EmlRefused, match="To line"):
        E.verify(raw, **{**ok, "sender": "bob@example.com"})
    with pytest.raises(E.EmlRefused, match="draft mark"):
        E.verify(raw, **{**ok, "draft": True})
    with_cc = raw.replace(
        b"To: ann@contractor.test", b"To: ann@contractor.test\nCc: bob@example.com", 1
    )
    with pytest.raises(E.EmlRefused, match="Cc line"):
        E.verify(with_cc, **ok)


def test_the_route_refuses_when_the_file_does_not_compare(
    tmp_path, client, monkeypatch
):
    _seed(tmp_path, form=docx(FORM_A))

    def broken(*_a, **_k):
        raise E.EmlRefused("the file was not made: test")

    monkeypatch.setattr(E, "verify", broken)
    got = client.get(URL)
    assert got.status_code == 409 and "the file was not made" in got.text
    assert _count_rows() == 0


# ------------------------------------------------------------------------------------------------------------- nothing is sent


def test_the_module_cannot_send_anything():
    source = Path(E.__file__).read_text()
    code = re.sub(r'"""[\s\S]*?"""', "", source)
    for word in (
        "smtplib",
        "import socket",
        "gmail_client",
        "gmail_auth",
        "gmail.send",
        "urllib",
        "requests",
        "httpx",
        "subprocess",
        "reader_transport",
        "claude_spend",
        ".send(",
    ):
        assert word not in code, word


def test_the_thread_is_read_from_the_stored_original_email_when_the_row_has_no_id(tmp_path, client):
    import hashlib

    from app.config import settings

    _seed(tmp_path, form=docx(FORM_A))
    folder = settings.data_dir / "technical_query_mail"
    folder.mkdir(parents=True, exist_ok=True)
    long_id = "<" + "kept90012" * 9 + "@mail.example.com>"  # as real mail programs write them: longer than one 78-character line
    raw = f"From: ann@contractor.test\r\nMessage-ID: {long_id}\r\nSubject: x\r\n\r\nWords.".encode()
    (folder / "m.eml").write_bytes(raw)

    def store(sha: str, path) -> None:
        with db.connect() as conn:
            conn.execute("UPDATE query_messages SET internet_message_id=NULL, raw_storage_ref=?, raw_message_hash=? WHERE query_id='q1'", (str(path), sha))

    def replied():
        return email.message_from_bytes(client.get(URL).content, policy=policy.default)["In-Reply-To"]

    good = hashlib.sha256(raw).hexdigest()
    store(good, folder / "m.eml")
    assert replied() == long_id
    written = client.get(URL).content
    assert f"In-Reply-To: {long_id}".encode() in written and f"References: {long_id}".encode() in written
    store("0" * 64, folder / "m.eml")  # not the file that was stored
    assert replied() is None
    outside = tmp_path / "outside.eml"
    outside.write_bytes(raw)
    store(good, outside)
    assert replied() is None

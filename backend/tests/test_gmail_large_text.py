"""A very large text of an e-mail, which Gmail names by an id instead of giving it, is fetched (E13, 28 Dec 2026). Invented text."""

import base64

import httpx
import pytest

from app.gmail_client import OTHER_NOT_READ, TEXT_NOT_READ, GmailApiClient


def _part(mime, id_=None, text=None, name="", charset="utf-8", parts=()):
    body = {"attachmentId": id_, "size": 9} if id_ else {"data": base64.urlsafe_b64encode(text.encode()).decode()} if text else {"size": 0}
    return {"mimeType": mime, "filename": name, "headers": [{"name": "Content-Type", "value": f'{mime}; charset="{charset}"'}], "body": body, "parts": list(parts)}


def _read(payload, files, asked=None):
    def google(_method, url, **_kwargs):
        request = httpx.Request("GET", url)
        if "/attachments/" not in url:
            return httpx.Response(200, json={"id": "m1", "payload": payload}, request=request)
        got = files[url.rsplit("/", 1)[1]]
        if asked is not None:
            asked.append(url.rsplit("/", 1)[1])
        return httpx.Response(got, request=request) if isinstance(got, int) else httpx.Response(200, json={"data": base64.urlsafe_b64encode(got).decode()}, request=request)

    return GmailApiClient("invented", google).message("m1")


def test_the_whole_text_is_read_and_a_file_is_not_fetched_with_it():
    asked: list[str] = []
    mail = _part("multipart/mixed", parts=[_part("multipart/alternative", parts=[_part("text/plain", "T"), _part("text/html", "H")]),
                                          _part("text/plain", "F", name="notes.txt"), _part("application/pdf", "P", name="form.pdf")])  # fmt: skip
    message = _read(mail, {"T": b"Which rating has the flange?", "H": b"<p>Which rating has the flange?</p>"}, asked)
    assert message.body.strip() == "Which rating has the flange?" and sorted(asked) == ["H", "T"]
    assert {(a["filename"], a["attachment_id"]) for a in message.attachments} == {("notes.txt", "F"), ("form.pdf", "P")}


def test_a_mail_that_is_one_large_text_is_read_in_its_own_letters():
    assert _read(_part("text/plain", "T", charset="windows-1252"), {"T": "size \u00bd \u2013 \u00d8".encode("cp1252")}).body == "size \u00bd \u2013 \u00d8"
    assert "size" in _read(_part("text/plain", "T", charset="no-such-name"), {"T": b"size \xbd"}).body


@pytest.mark.parametrize("answer", [404, 400, b""])
def test_a_text_gmail_does_not_have_is_said_in_the_mail(answer):
    assert _read(_part("text/html", "H"), {"H": answer}).body.strip() == TEXT_NOT_READ
    both = _part("multipart/alternative", parts=[_part("text/plain", "T"), _part("text/html", text="<p>Which rating has the flange?</p>")])
    assert _read(both, {"T": answer}).body.strip() == "Which rating has the flange?"
    other = _part("multipart/alternative", parts=[_part("text/plain", text="Which rating has the flange?"), _part("text/html", "H")])
    assert _read(other, {"H": answer}).body == f"Which rating has the flange?\n\n{OTHER_NOT_READ}"
    mixed = _part("multipart/mixed", parts=[_part("text/html", "H"), _part("application/pdf", "P", name="a.pdf"), _part("text/html", text="<p>Sent from a phone</p>")])
    nested = _read(_part("multipart/alternative", parts=[_part("text/plain", text="Which rating has the flange?"), mixed]), {"H": answer}).body
    assert nested.startswith("Which rating has the flange?") and "Sent from a phone" in nested and nested.endswith(OTHER_NOT_READ)
    neither = _part("multipart/alternative", parts=[_part("text/plain", "T"), _part("text/html", "H")])
    assert _read(neither, {"T": answer, "H": answer}).body.strip() == TEXT_NOT_READ


@pytest.mark.parametrize("answer", [401, 403, 429, 503])
def test_an_outage_is_no_empty_mail(answer):
    with pytest.raises(httpx.HTTPStatusError):
        _read(_part("text/plain", "T"), {"T": answer})


def test_a_short_mail_is_asked_for_once_only():
    asked: list[str] = []
    assert _read(_part("text/plain", text="Which pipe?"), {}, asked).body == "Which pipe?" and asked == []
    assert _read(_part("text/plain"), {}, asked).body == "" and asked == []

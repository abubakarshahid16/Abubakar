"""One file of an e-mail that cannot be stored never takes the others with it (E3, 28 Dec 2026). Whole way from the mail to the page's data. Invented text."""

import base64
import io
import sqlite3
import zipfile

import httpx
import pytest

from app import (
    db,
    gmail_client,
    gmail_import_jobs,
    gmail_worker,
    technical_query_unread,
)
from app import technical_queries as tq
from app import technical_query_jobs as J
from tests.test_tq_bundle_split import (  # noqa: F401 - `store` is the fixture
    PRE,
    _pdf,
    store,
)

NO_PDF = b"\r\n" + _pdf(["Enclosure with a blank line before its header"])


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


def _zip(files: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


class _Gmail:
    """`files`: (name, content); a content that is an exception is raised when the file is asked for, as often as it stands in `wrong`."""

    def __init__(self, files, wrong: Exception | None = None, times: int = 0):
        body = "Please answer the attached."
        self.files, self.wrong, self.times = dict(files), wrong, times
        parts = [{"mimeType": "text/plain", "body": {"data": _b64(body.encode()), "size": len(body)}}]
        parts += [{"mimeType": "application/pdf", "filename": n, "body": {"attachmentId": n, "size": len(d)} if d is not None else {"size": 0}, "headers": []} for n, d in files]
        head = {"From": "eng@vendor.example", "To": "me@co.example", "Subject": f"{PRE}TQ-00940 Pipe"}
        self.payload = {"id": "m1", "threadId": "t1", "internalDate": "1798000000000", "labelIds": ["L"],
                        "payload": {"mimeType": "multipart/mixed", "headers": [{"name": k, "value": v} for k, v in head.items()], "parts": parts}}  # fmt: skip

    def message(self, _id):
        return gmail_client.normalize_message(self.payload)

    def raw_message(self, _id):
        return b"raw"

    def attachment(self, _message, name):
        if self.wrong and self.times and name == "enclosure.pdf":
            self.times -= 1
            raise self.wrong
        return self.files[name]


@pytest.fixture
def poll(store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(J, "AUTO_START", False)
    scope = type("S", (), {"readable_with_attachments": frozenset(), "user_id": "u1", "is_admin": True, "unrestricted": True})()
    monkeypatch.setattr("app.access.scope_for_user", lambda _u: scope)

    def once(client) -> str:
        try:
            gmail_worker.process_history(client, "0", "u1", mailbox_id="box", message_ids=["m1"], label_id="L", mailbox_address="me@co.example")
        except Exception as exc:  # noqa: BLE001 - the poll tries the message again
            return type(exc).__name__
        return ""

    return once


def _files() -> dict:
    with db.connect() as conn:
        q = conn.execute("SELECT query_id FROM query_messages WHERE provider_message_id='m1'").fetchone()[0]
        jobs = conn.execute("SELECT COUNT(*) FROM query_evidence_jobs WHERE query_id=?", (q,)).fetchone()[0]
    return {a["filename"]: (a["document_id"] is not None, a["scan_status"], a["scan_detail"]) for a in tq.get(q, "u1", True, True)["messages"][0]["attachments"]} | {"jobs": jobs}


GOOD = _pdf([f"Code: {PRE}TQ-00940\nPlease confirm the pipe."])


@pytest.mark.parametrize("bad_first", [True, False])
@pytest.mark.parametrize(("bad", "why"), [(NO_PDF, "not a PDF"), (None, "holds no content")], ids=["no_pdf", "empty"])
def test_a_file_that_is_not_accepted_is_named_and_the_form_is_read_at_the_first_poll(poll, bad, why, bad_first):
    files = [("enclosure.pdf", bad), ("form.pdf", GOOD)]
    assert poll(_Gmail(files if bad_first else files[::-1])) == ""
    now = _files()
    assert now["form.pdf"][0] and now["jobs"] == 1
    stored, status, detail = now["enclosure.pdf"]
    assert not stored and status == "static_check_unreadable" and why in detail


@pytest.mark.parametrize("bad_first", [True, False])
def test_a_file_that_comes_at_the_second_try_is_read_and_the_form_was_there_at_once(poll, bad_first):
    files = [("enclosure.pdf", _pdf(["Invented enclosure"])), ("form.pdf", GOOD)]
    client = _Gmail(files if bad_first else files[::-1], ValueError("half a file"), 1)
    assert poll(client) == "ValueError"
    assert _files()["form.pdf"][0] and _files()["jobs"] == 0  # not prepared without a paper that may still come
    assert poll(client) == ""
    assert _files()["enclosure.pdf"][0] and _files()["jobs"] == 1


def test_a_file_that_never_comes_is_named_after_the_last_try_and_the_query_is_prepared(poll):
    client = _Gmail([("form.pdf", GOOD), ("enclosure.pdf", _pdf(["Invented enclosure"]))], ValueError("half a file"), 99)
    assert [poll(client) for _ in range(3)] == ["ValueError", "ValueError", ""]
    now = _files()
    assert now["form.pdf"][0] and now["jobs"] == 1 and now["enclosure.pdf"][2] == gmail_worker.GIVEN_UP
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM query_messages").fetchone()[0] == 1


def test_a_network_fault_is_never_the_last_try(poll):
    client = _Gmail([("form.pdf", GOOD), ("enclosure.pdf", _pdf(["Invented enclosure"]))], httpx.ConnectError("no network"), 5)
    assert [poll(client) for _ in range(5)] == ["ConnectError"] * 5
    assert _files()["enclosure.pdf"][1] == "pending"
    assert poll(client) == "" and _files()["enclosure.pdf"][0] and _files()["jobs"] == 1


def _by_hand(client, **more):
    given = {"id": "box", "email": "me@co.example", "owner_user_id": "u1"}
    return gmail_import_jobs._read_one("j1", client, given, "L", None, "m1", lambda: None, **more)


def test_a_file_given_up_comes_when_the_mail_is_imported_again_and_the_reply_is_prepared_again(poll, monkeypatch):
    again = []
    monkeypatch.setattr("app.technical_query_auto.refresh", lambda *a, **_k: again.append(a[0]))
    client = _Gmail([("enclosure.pdf", _pdf(["Invented enclosure"])), ("form.pdf", GOOD)], sqlite3.OperationalError("database is locked"), 2)
    assert _by_hand(client) is False and _files()["enclosure.pdf"][1] == "pending" and _files()["jobs"] == 0  # tried again by itself
    assert _by_hand(client, last_try=True)
    assert _files()["enclosure.pdf"][2] == gmail_worker.GIVEN_UP and _files()["jobs"] == 1
    with db.connect() as conn:
        q = conn.execute("SELECT query_id FROM query_messages WHERE provider_message_id='m1'").fetchone()[0]
        conn.execute("UPDATE query_evidence_jobs SET state='done'")
        assert "enclosure.pdf" in technical_query_unread.files_missing(conn, q)
    _by_hand(client)
    assert _files()["enclosure.pdf"][0] and tq.get(q, "u1", True, True)["files_missing"] is None
    assert again == [q]


@pytest.mark.parametrize("code", [401, 403])
def test_a_withdrawn_grant_is_never_a_fault_of_the_file(poll, code):
    ask = httpx.Request("GET", "https://example.invalid")
    client = _Gmail([("form.pdf", GOOD), ("enclosure.pdf", GOOD)], httpx.HTTPStatusError("no", request=ask, response=httpx.Response(code, request=ask)), 9)
    with pytest.raises(httpx.HTTPStatusError):
        _by_hand(client, last_try=True)
    assert [poll(client) for _ in range(4)] == ["HTTPStatusError"] * 4  # the job's own rule for a mailbox takes it
    assert _files()["enclosure.pdf"][1] == "pending" and gmail_worker._tries("box", "m1") == 0


def test_one_file_comes_late_while_another_still_fails_and_the_reply_is_prepared_with_it(poll, monkeypatch):
    again = []
    monkeypatch.setattr("app.technical_query_auto.refresh", lambda *a, **_k: again.append(a[0]))
    client = _Gmail([("enclosure.pdf", _pdf(["Invented enclosure"])), ("form.pdf", GOOD)])
    real = client.attachment
    broken = {"enclosure.pdf", "form.pdf"}

    def ask(message, name):
        if name in broken:
            raise ValueError("half a file")
        return real(message, name)

    client.attachment = ask
    _by_hand(client, last_try=True)
    broken.discard("form.pdf")
    assert _by_hand(client)
    assert _files()["form.pdf"][0] and _files()["enclosure.pdf"][2] == gmail_worker.GIVEN_UP and len(again) == 1


@pytest.mark.parametrize("in_zip", [False, True])
def test_a_late_file_is_used_although_another_one_stops_the_import_again(poll, monkeypatch, in_zip):
    again = []
    monkeypatch.setattr("app.technical_query_auto.refresh", lambda *a, **_k: again.append(a[0]))
    one, two = _pdf(["Invented first"]), _pdf(["Invented second"])
    client = _Gmail([("form.pdf", GOOD)] + ([("papers.zip", _zip({"one.pdf": one, "two.pdf": two}))] if in_zip else [("one.pdf", one), ("two.pdf", two)]))
    take, get = gmail_worker.take_in, client.attachment
    broken = {"one.pdf": ValueError("x"), "two.pdf": ValueError("x"), "papers.zip": ValueError("x")}

    def ask(message, name):
        if name in broken:
            raise broken[name]
        return get(message, name)

    def store_it(q, a, name, *rest):
        if in_zip and name in broken:
            raise broken[name]
        return take(q, a, name, *rest)

    client.attachment = ask
    monkeypatch.setattr(gmail_worker, "take_in", store_it)
    assert _by_hand(client, last_try=True)
    broken = {"two.pdf": httpx.ConnectError("no network")}
    with pytest.raises(httpx.ConnectError):
        _by_hand(client)
    assert _files()["one.pdf"][0] and len(again) == 1
    broken = {"two.pdf": ValueError("x")}
    assert _by_hand(client, last_try=True)
    assert len(again) == 1 and _files()["two.pdf"][2] == gmail_worker.GIVEN_UP
    broken = {}
    assert _by_hand(client)
    assert _files()["two.pdf"][0] and len(again) == 2


def test_a_file_still_to_come_when_another_late_one_was_used_is_used_too(poll, monkeypatch):
    again = []

    def refresh(q, *_a, **_k):
        again.append(q)
        with db.connect() as conn:
            conn.execute("UPDATE query_evidence_jobs SET created_at='2099-01-01T00:00:00Z' WHERE query_id=?", (q,))

    monkeypatch.setattr("app.technical_query_auto.refresh", refresh)
    client = _Gmail([("form.pdf", GOOD), ("one.pdf", _pdf(["Invented first"])), ("two.pdf", _pdf(["Invented second"]))])
    get, broken = client.attachment, {"one.pdf": ValueError("x")}

    def ask(message, name):
        if name in broken:
            raise broken[name]
        return get(message, name)

    client.attachment = ask
    _by_hand(client, last_try=True)
    with db.connect() as conn:  # two.pdf is as if it had not been there yet
        conn.execute("UPDATE query_attachments SET document_id=NULL, scan_status='pending' WHERE filename='two.pdf'")
    broken = {"two.pdf": httpx.ConnectError("no network")}
    with pytest.raises(httpx.ConnectError):
        _by_hand(client)
    broken = {}
    _by_hand(client)
    assert len(again) == 2
    _by_hand(client)
    assert len(again) == 2  # nothing new came


def test_a_file_added_after_the_reply_of_a_person_is_said_beside_it(poll):
    poll(_Gmail([("form.pdf", GOOD)]))
    with db.connect() as conn:
        q = conn.execute("SELECT query_id FROM query_messages WHERE provider_message_id='m1'").fetchone()[0]
        assert technical_query_unread.files_missing(conn, q) is None
        conn.execute("INSERT INTO query_drafts(id,query_id,version,answer,created_at) VALUES ('d1',?,1,'b','2020-01-01T00:00:00Z')", (q,))
        assert "added after this reply" in technical_query_unread.files_missing(conn, q)


def test_a_file_sent_again_later_is_not_called_unread(poll):
    poll(_Gmail([("enclosure.pdf", NO_PDF), ("form.pdf", GOOD)]))
    with db.connect() as conn:
        q = conn.execute("SELECT query_id FROM query_messages WHERE provider_message_id='m1'").fetchone()[0]
        assert "enclosure.pdf" in technical_query_unread.files_missing(conn, q)
        doc = conn.execute("SELECT document_id FROM query_attachments WHERE document_id IS NOT NULL").fetchone()[0]
        conn.execute("INSERT INTO query_messages(id,query_id,provider,mailbox_id,provider_message_id,from_address,to_addresses,cc_addresses,subject,body,received_at,created_at,is_inbound) "
                     "SELECT 'later',query_id,provider,mailbox_id,'m2',from_address,to_addresses,cc_addresses,subject,body,'2027-01-01T00:00:00Z',created_at,1 FROM query_messages WHERE provider_message_id='m1'")  # fmt: skip
        conn.execute("INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,created_at,document_id) VALUES ('a9','later','enclosure.pdf','application/pdf',1,'x',?)", (doc,))
        assert technical_query_unread.files_missing(conn, q) is None


@pytest.mark.parametrize("inside", [False, True])
def test_a_zip_given_up_is_opened_when_the_mail_is_imported_again(poll, monkeypatch, inside):
    client = _Gmail([("papers.zip", _zip({"one.pdf": GOOD, "two.pdf": _pdf(["Invented enclosure"])}))])
    name, real = ("take_in", gmail_worker.take_in) if inside else ("_content", gmail_worker._content)

    def broken(*args):
        if not inside or args[2] == "one.pdf":
            raise OSError("disk")
        return real(*args)

    monkeypatch.setattr(gmail_worker, name, broken)
    assert _by_hand(client, last_try=True) is True
    now = _files()
    assert now["papers.zip"][1:] == ("static_check_unreadable", gmail_worker.GIVEN_UP)
    assert not inside or (now["two.pdf"][0] and now["one.pdf"][2] == gmail_worker.GIVEN_UP)
    monkeypatch.setattr(gmail_worker, name, real)
    _by_hand(client)
    now = _files()
    assert now["one.pdf"][0] and now["two.pdf"][0] and now["papers.zip"][1] == "zip_opened"


def test_a_form_that_comes_late_still_gets_its_own_query(poll):
    files = [(f"{n}.pdf", _pdf([f"Code: {PRE}TQ-0094{n}\nPlease confirm the pipe {n}."])) for n in (1, 2)]
    client = _Gmail([*files, ("enclosure.pdf", _pdf([f"Code: {PRE}TQ-00943\nPlease confirm the pipe 3."]))], ValueError("half a file"), 1)
    client.payload["payload"]["headers"][2]["value"] = "Three invented forms"
    _by_hand(client, last_try=True)
    _by_hand(client)
    with db.connect() as conn:
        assert {f"{PRE}TQ-94{n}" for n in (1, 2, 3)} <= {r[0] for r in conn.execute("SELECT ref_key FROM technical_queries")}


@pytest.mark.parametrize(("name", "size", "said"), [
    ("list.xlsx", 9_000, True), ("list.xlsm", 9_000, True), ("old.doc", 9_000, True), ("drawing.dwg", 9_000, True), ("no ending", 10, True), ("photo.png", 90_000, True),
    ("logo.png", 2_000, False), ("shared.png", 50_000, False), ("shared.png", 900_000, True), ("smime.p7s", 9_000, False), ("person.vcf", 9_000, False), ("late.pdf", 9_000, False),
])  # fmt: skip
def test_every_file_nobody_read_is_named_beside_the_reply_and_a_logo_is_not(poll, name, size, said):
    poll(_Gmail([("form.pdf", GOOD)]))
    with db.connect() as conn:
        m, q = conn.execute("SELECT id, query_id FROM query_messages WHERE provider_message_id='m1'").fetchone()
        assert technical_query_unread.files_missing(conn, q) is None
        kind = "image/png" if name.endswith(".png") else "application/octet-stream"
        put = "INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,created_at) VALUES (?,?,?,?,?,'x')"
        conn.execute(put, ("a8", m, name, kind, size))
        if name == "shared.png":
            conn.execute("INSERT INTO technical_queries(id,subject,status,received_at,created_at,updated_at) VALUES ('q2','s','drafting','x','x','x')")
            conn.execute("INSERT INTO query_messages(id,query_id,provider,mailbox_id,provider_message_id,from_address,to_addresses,cc_addresses,subject,body,received_at,created_at,is_inbound) "
                         "SELECT 'other','q2',provider,mailbox_id,'m9',from_address,to_addresses,cc_addresses,subject,body,received_at,created_at,1 FROM query_messages WHERE id=?", (m,))  # fmt: skip
            conn.execute(put, ("a9", "other", name, kind, size))
        line = technical_query_unread.files_missing(conn, q)
        assert (line == f"Not read, so this reply does not know what stands in it: {name}. Open it yourself.") if said else line is None


def test_a_drawing_or_a_photo_in_a_zip_is_named(poll):
    poll(_Gmail([("form.pdf", GOOD), ("papers.zip", _zip({"plan.tif": b"x" * 50_000, "calc.xlsx": b"x"}))]))
    with db.connect() as conn:
        q = conn.execute("SELECT query_id FROM query_messages WHERE provider_message_id='m1'").fetchone()[0]
        assert "plan.tif, calc.xlsx" in technical_query_unread.files_missing(conn, q)


def test_each_form_of_one_mail_names_the_unread_file_that_came_with_it(poll):
    files = [(f"{n}.pdf", _pdf([f"Code: {PRE}TQ-0094{n}\nPlease confirm the pipe {n}."])) for n in (1, 2)]
    client = _Gmail([*files, ("calc.xlsx", b"x")])
    client.payload["payload"]["headers"][2]["value"] = "Two invented forms"
    poll(client)
    with db.connect() as conn:
        rows = conn.execute("SELECT id FROM technical_queries WHERE ref_key IS NOT NULL").fetchall()
        assert len(rows) == 2 and all("calc.xlsx" in (technical_query_unread.files_missing(conn, r[0]) or "") for r in rows)


@pytest.mark.parametrize(("status", "said"), [("failed", True), ("stopped", True), ("ready", False), ("queued", False)])
def test_a_paper_whose_reading_failed_is_named_too(poll, status, said):
    poll(_Gmail([("form.pdf", GOOD)]))
    with db.connect() as conn:
        q = conn.execute("SELECT query_id FROM query_messages WHERE provider_message_id='m1'").fetchone()[0]
        conn.execute("UPDATE documents SET status=?", (status,))
        assert bool(technical_query_unread.files_missing(conn, q)) is said

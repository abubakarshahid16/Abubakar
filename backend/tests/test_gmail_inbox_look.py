"""A mail of the inbox without the chosen label is taken in when it names a question, else said on the page, never silent (live, 25 Dec 2026).
Fake Gmail; INVENTED numbers and names only."""

from __future__ import annotations

import io
import zipfile

import httpx
import pytest
from fastapi import HTTPException

from app import db, gmail_import_jobs, gmail_inbox_look, gmail_worker
from app.access import AccessScope
from app.api import technical_queries as api
from app.config import settings
from app.gmail_client import GmailMessage
from tests.test_tq_g_feature_off import on, storage  # noqa: F401 - helpers, fixture
from tests.test_tq_live_fix import OWNER, mailbox

NUMBER = "INV01-ABC-XYZ-CFC-00071"


def zipped(*names):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in names:
            z.writestr(n, b"invented")
    return out.getvalue()


class Gmail:
    def __init__(self):
        self.mails, self.new, self.lost, self.broken, self.meanwhile = {}, [], False, {}, []

    def add(self, mid, subject="Hello", labels=("INBOX", "CATEGORY_PERSONAL"), files=(), sender="a@contractor.example", thread=None, at="2099-01-01T00:00:00Z", new=True):
        papers = [{"filename": n, "media_type": "x", "size_bytes": 0, "attachment_id": f"{mid}/{i}", "inline_data": None, "inline_picture": False} for i, (n, _) in enumerate(files)]
        self.mails[mid] = (GmailMessage(mid, thread or f"t-{mid}", sender, [], [], subject, "Invented words.", at, papers, tuple(labels)), [d for _, d in files])
        if new:
            self.new.append(mid)

    def _of(self, label, ids):
        return [m for m in ids if label in self.mails[m][0].label_ids]

    def history_delta(self, cursor, label):
        if self.lost:
            r = httpx.Response(404, request=httpx.Request("GET", "https://example.test"))
            raise httpx.HTTPStatusError("gone", request=r.request, response=r)
        return self._of(label, self.new), "h2"

    def profile(self):
        return {"historyId": "h9"}

    def list_message_ids(self, label, limit=0):
        if self.meanwhile:
            self.meanwhile.pop()()
        return self._of(label, self.mails)

    def message(self, mid):
        if mid in self.broken:
            raise self.broken[mid]
        return self.mails[mid][0]

    def attachment(self, mid, aid):
        return self.mails[mid][1][int(aid.split("/")[1])]

    def raw_message(self, mid):
        return b"From: a@b.example\n\n" + mid.encode()


@pytest.fixture
def box(storage, monkeypatch):  # noqa: F811
    on(monkeypatch)
    monkeypatch.setattr(settings, "gmail_inbox_look_enabled", True)
    monkeypatch.setattr(gmail_worker, "auto_prepare", lambda *a, **k: None)
    monkeypatch.setattr(gmail_import_jobs, "AUTO_START", False)
    mailbox("active", "L1")
    return Gmail()


def poll(gmail):
    with db.connect() as conn:
        conn.execute("UPDATE gmail_mailboxes SET last_history_id='h1' WHERE id='mb'")
    done = gmail_worker.poll_mailbox(gmail, "mb", "u1")
    gmail.new.clear()
    return done


def said():
    with db.connect() as conn:
        return [r["id"] for r in gmail_inbox_look.not_taken(conn, "mb")]


def held():
    with db.connect() as conn:
        return [r[0] for r in conn.execute("SELECT provider_message_id FROM query_messages ORDER BY 1")]


def test_the_mail_that_was_missed_is_taken_in_without_the_label(box):
    box.add("m1", "Five clarifications", files=[("all.zip", zipped(f"{NUMBER}.docx", "INV01-ABC-XYZ-CFC-00072.docx"))])
    assert len(poll(box)) == 1
    assert held()[0] == "m1" and said() == []


@pytest.mark.parametrize("how", [{"subject": f"{NUMBER} pump"}, {"files": [(f"{NUMBER}.docx", b"x")]}])
def test_a_number_in_the_subject_or_a_file_name_is_enough(box, how):
    box.add("m1", **how)
    poll(box)
    assert held() == ["m1"] and said() == []


def test_a_mail_in_the_thread_of_a_held_question_is_taken_in(box):
    box.add("m1", f"{NUMBER} pump", thread="t")
    poll(box)
    box.add("m2", "A reminder", thread="t")
    poll(box)
    assert held() == ["m1", "m2"]


def test_what_names_nothing_is_said_never_silent_and_never_taken_in(box):
    box.add("m1", "Please see this")
    box.add("m2", "Bare TQ-12")
    box.add("m3", "A notice", labels=("INBOX", "CATEGORY_UPDATES"), files=[("Scan.pdf", b"x")])
    assert poll(box) == [] and held() == []
    assert sorted(said()) == ["m1", "m2", "m3"]


def test_advertisements_own_mails_and_drafts_are_passed_over(box):
    box.add("m1", "Sale", labels=("INBOX", "CATEGORY_PROMOTIONS"))
    box.add("m2", NUMBER, sender="box@example.test")
    box.add("m3", NUMBER, labels=("INBOX", "DRAFT"))
    poll(box)
    assert held() == [] and said() == []


def test_a_mail_labelled_later_comes_in_once(box):
    box.add("m1", "Please see this")
    poll(box)
    assert said() == ["m1"]
    box.add("m1", "Please see this", labels=("INBOX", "L1"))
    poll(box)
    assert held() == ["m1"] and said() == []
    box.add("m1", "Please see this", labels=("INBOX", "L1"))
    poll(box)
    assert held() == ["m1"]


def test_the_first_look_only_says_an_old_question(box):
    box.add("m1", NUMBER, at="2026-01-01T00:00:00Z", new=False)
    box.add("m2", "An old mail", at="2026-01-01T00:00:00Z", new=False)
    poll(box)
    assert held() == [] and said() == ["m1"]
    box.add("m1", NUMBER, at="2026-01-01T00:00:00Z")  # moved in the mailbox: still old
    poll(box)
    assert held() == [] and said() == ["m1"]


def test_after_google_forgot_the_place_nothing_is_lost_silently(box):
    poll(box)
    box.add("m1", NUMBER)
    box.add("m2", "Please see this", files=[("Scan.pdf", b"x")])
    box.lost = True
    poll(box)
    assert held() == ["m1"] and said() == ["m2"]
    gmail_inbox_look.decide("mb", "m2", False)
    poll(box)
    assert held() == ["m1"] and said() == []


def test_a_mail_that_comes_during_the_first_look_is_a_new_one(box, monkeypatch):
    clock = iter(f"2026-01-01T00:00:{n:02d}Z" for n in range(60))
    monkeypatch.setattr(gmail_inbox_look, "now", lambda: next(clock))
    box.add("m0", "An old mail", at="2025-01-01T00:00:00Z", new=False)
    box.meanwhile = [lambda: box.add("m1", "Please see this", at="2026-01-01T00:00:00.5Z", new=False), lambda: None]
    poll(box)
    box.new.append("m1")
    poll(box)
    assert said() == ["m1"]


def test_a_label_set_and_taken_off_again_loses_nothing(box):
    box.add("m1", "Please see this")
    poll(box)
    history = box.history_delta
    box.history_delta = lambda cursor, label: (["m1"], "h2") if label == "L1" else history(cursor, label)
    poll(box)
    assert held() == [] and said() == ["m1"]


def test_a_person_reads_it_in_or_says_no(box, monkeypatch):
    box.add("m1", "One")
    box.add("m2", "Two")
    poll(box)
    asked = []
    monkeypatch.setattr(gmail_import_jobs, "check_now", asked.append)
    api.gmail_not_taken("mb", "m2", api.NotTakenIn(read_it_in=False), OWNER)
    out = api.gmail_not_taken("mb", "m1", api.NotTakenIn(read_it_in=True), OWNER)
    assert asked == ["mb"] and out["items"][0]["not_taken"] == []
    poll(box)
    assert held() == ["m1"] and said() == []
    box.add("m2", "Two")
    poll(box)
    assert said() == [] and held() == ["m1"]


def test_only_the_owner_of_the_mailbox_decides(box):
    for scope, code in ((AccessScope("u2", frozenset(), capabilities=OWNER.capabilities), 404), (AccessScope("u1", frozenset()), 403)):
        with pytest.raises(HTTPException) as refused:
            api.gmail_not_taken("mb", "m1", api.NotTakenIn(read_it_in=True), scope)
        assert refused.value.status_code == code


def test_a_mail_that_cannot_be_looked_at_is_said_and_the_labelled_one_still_comes_in(box):
    box.add("m1", "Labelled", labels=("INBOX", "L1"))
    box.add("m2", "Broken")
    box.broken["m2"] = ValueError("x")
    poll(box)
    with db.connect() as conn:
        assert held() == ["m1"] and len(gmail_worker.given_up(conn, "mb")) == 1


def refused(code):
    r = httpx.Response(code, request=httpx.Request("GET", "https://example.test"))
    return httpx.HTTPStatusError("no", request=r.request, response=r)


@pytest.mark.parametrize("fault", [httpx.ConnectError("x"), refused(401), refused(403), refused(429), refused(503)])
def test_an_outage_keeps_the_place(box, fault):
    box.add("m1", "Any")
    box.broken["m1"] = fault
    with pytest.raises(httpx.HTTPError):
        poll(box)
    with db.connect() as conn:
        assert conn.execute("SELECT last_history_id FROM gmail_mailboxes").fetchone()[0] == "h1"


def test_the_way_back(box, monkeypatch):
    monkeypatch.setattr(settings, "gmail_inbox_look_enabled", False)
    box.add("m1", NUMBER)
    assert poll(box) == [] and held() == [] and said() == []


def test_the_way_back_hides_the_list_it_no_longer_serves(box, monkeypatch):
    box.add("m1", "One")
    poll(box)
    monkeypatch.setattr(settings, "gmail_inbox_look_enabled", False)
    assert said() == []

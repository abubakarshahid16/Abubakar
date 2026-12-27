"""The correspondence inbox of the TQ and CFC page (owner, 23 Dec 2026): received and follow-up times, the Saudi day, the response deadline
read from a form, the status and the next action. Invented numbers, names and dates only; no model, no network."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from app import attachment_safety, db, upload
from app import technical_queries as tq
from app import technical_query_inbox as I
from tests.test_tq_bundle_split import PRE, _pdf, store  # noqa: F401 - `store` is the fixture

TODAY = date(2026, 3, 10)


@pytest.fixture(autouse=True)
def fixed_day(monkeypatch, store):  # noqa: F811
    monkeypatch.setattr(I, "today", lambda: TODAY)
    monkeypatch.setattr(I, "_read_later", lambda ids: None)


def _mail(mid: str, at: str, number="CFC-00901", files: dict[str, bytes] | None = None, thread: str | None = None, sender="a@vendor.example", owner="u1") -> str:
    rows = {n: upload.ingest(io.BytesIO(data), n, split_merged=False)[0] for n, data in (files or {}).items()}
    item, _ = tq.import_message(
        {"provider": "synthetic", "mailbox_id": "box", "provider_message_id": mid, "provider_thread_id": thread, "from_address": sender,
         "subject": f"{PRE}{number} Invented tank", "body": "Please see attached.", "received_at": at,
         "attachments": [{"filename": n, "media_type": "application/x", "size_bytes": len(d), "sha256": rows[n]["sha256"]} for n, d in (files or {}).items()]},
        owner, True, True)  # fmt: skip
    for a in (a for a in item["messages"][-1]["attachments"] if a["filename"] in rows):
        tq.link_attachment(item["id"], a["id"], rows[a["filename"]]["id"], owner, owner, True, True)
    with db.connect() as conn:
        conn.execute("UPDATE query_attachments SET scan_status=? WHERE document_id IS NOT NULL", (attachment_safety.CLEAN,))
    return item["id"]


def _line(query_id: str, readable=None) -> dict:
    with db.connect() as conn:
        ids = [r[0] for r in conn.execute("SELECT document_id FROM query_attachments WHERE document_id IS NOT NULL")]
    I.read_waiting(ids)
    rows = [r for r in tq.list_queries("u1", True, True) if r["id"] == query_id]
    with db.connect() as conn:
        return I.describe(conn, rows, readable)[query_id]


def _set(query_id: str, **fields):
    with db.connect() as conn:
        for k, v in fields.items():
            conn.execute(f"UPDATE technical_queries SET {k}=? WHERE id=?", (v, query_id))


def _form(line: str, number="CFC-00901") -> bytes:
    return _pdf([f"Code: {PRE}{number}\nSubject: Invented tank\n{line}\nPlease confirm the invented lining."])


def _word(body: str) -> bytes:
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", f"<w:document {ns}><w:body>{body}</w:body></w:document>")
    return out.getvalue()


def _p(text: str) -> str:
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" if text else "<w:p/>"


def _table(*rows: list[str]) -> str:
    cell = lambda t: f"<w:tc>{t if t.startswith('<') else _p(t)}</w:tc>"  # noqa: E731
    return "<w:tbl>" + "".join("<w:tr>" + "".join(cell(t) for t in row) + "</w:tr>" for row in rows) + "</w:tbl>"


# ---------------------------------------------------------------------------------------------------------------- the day and the row


def test_the_day_turns_at_21_00_utc():
    before, after = _mail("m1", "2026-03-09T20:59:59Z", "CFC-00901"), _mail("m2", "2026-03-09T21:00:00Z", "CFC-00902")
    assert (_line(before)["day"], _line(after)["day"]) == ("2026-03-09", "2026-03-10")


def test_a_time_with_another_zone_or_none_is_read_right():
    assert I.saudi_day("2026-03-10T01:30:00+05:00") == date(2026, 3, 9)  # 20:30 UTC
    assert I.saudi_day("2026-03-09 21:30:00") == date(2026, 3, 10)  # no zone: UTC, as stored
    assert I.saudi_day("2026-03-09") == date(2026, 3, 9)


def test_a_follow_up_is_the_same_row_under_the_new_day():
    first = _mail("m1", "2026-03-01T08:00:00Z")
    again = _mail("m2", "2026-03-10T05:00:00Z")
    assert again == first and len(tq.list_queries("u1", True, True)) == 1
    line = _line(first)
    assert (line["received_at"], line["follow_up_at"], line["day"]) == ("2026-03-01T08:00:00Z", "2026-03-10T05:00:00Z", "2026-03-10")


def test_one_mail_has_no_follow_up_and_our_own_reply_is_none():
    q = _mail("m1", "2026-03-01T08:00:00Z")
    _mail("m2", "2026-03-10T05:00:00Z")
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET is_inbound=0 WHERE provider_message_id='m2'")
    assert _line(q)["follow_up_at"] is None and _line(q)["day"] == "2026-03-01"


def test_a_mail_with_a_bad_date_is_kept_and_never_guessed():
    q = _mail("m1", "2026-03-01T08:00:00Z")
    _set(q, received_at="not a date")
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET received_at='32 March'")
    line = _line(q)
    assert (line["received_at"], line["day"], line["latest_at"]) == (None, None, None)
    assert line["status"] == "In progress"


# ---------------------------------------------------------------------------------------------------------------- the deadline


@pytest.mark.parametrize(
    ("line", "day"),
    [
        ("Required response date: 25 Mar 2026", "2026-03-25"),
        ("Response required by: Wednesday, 25th March 2026", "2026-03-25"),
        ("Response Required By (dd/mm/yyyy): 25/03/2026", "2026-03-25"),
        ("Reply needed by 2026-03-25", "2026-03-25"),
        ("Due date: March 25, 2026", "2026-03-25"),
        ("Response required by:\n25.03.2026", "2026-03-25"),
        ("Response required by: 25 Mar 2026  Rev. 0  Page 1/2", "2026-03-25"),
        ("Response due date 25-Mar-26   Issued 01-Mar-26", "2026-03-25"),
        ("Deadline for reply: 05/05/2026", "2026-05-05"),
    ],
)
def test_a_deadline_is_read_whatever_the_form_calls_it(line, day):
    said = _line(_mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form(line)}))
    assert (said["deadline"], said["deadline_state"], said["deadline_note"]) == (day, "form", None)


@pytest.mark.parametrize(
    ("line", "why", "day"),
    [
        ("Response required by: 03/04/2026", "day_or_month", "2026-04-03"),
        ("Response required by: 12/03/2026", "day_or_month", "2026-03-12"),
        ("Response required by: 25 Feb 2025", "before", "2025-02-25"),
        ("Response required by: 25 Mar 2026, revised to 28 Mar 2026", "two_dates", "2026-03-28"),
        *((f"Response required by: 25 Mar 2026 {said} 28 Mar 2026", "two_dates", "2026-03-28") for said in (
            "postponed to", "(revised date:", "(new date", ", extension till", "superseded by", "Rev 1", "revised by COMPANY", "12:00 /", "or", "/", "deferred to", "amended to", "updated:")),
        ("Response required by: 25 Mar 2026 revised to 28 Mar", "two_dates", "2026-03-25"),
        ("Response required by: 25 Mar 2026 shifted to 28/03", "two_dates", "2026-03-25"),
        ("Response required by: 25/12/0026", "unreadable", None),
        ("Response required by: As per Contract", "contract", None),
        ("Response required by: 25 Mar 2028", "far", "2028-03-25"),
        ("Response required by: 25 March", "year", None),
        ("Response required by: 25/03", "year", None),
        ("Response required by: 31/02/2026", "unreadable", None),
        ("Response required by: 25 Mar 2026\nReply needed by: 28 Mar 2026", "two_dates", "2026-03-28"),
        ("Response required within 7 days", "days", None),
        ("Date issued:\nResponse required by:\n01 Mar 2026\n25 Mar 2026", "two_dates", "2026-03-25"),
        ("Date issued:\nResponse required by:\n05 Mar 2026", "whose", "2026-03-05"),
        ("Response required by:\nDate issued:\n01 Mar 2026", "unreadable", None),
    ],
)
def test_a_date_that_is_not_plain_is_asked_about(line, why, day):
    said = _line(_mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form(line)}))
    assert (said["deadline"], said["deadline_state"], said["deadline_note"]) == (day, "uncertain", I.NOTES[why])
    assert said["days_left"] is None  # a doubtful date is never counted


@pytest.mark.parametrize(
    "line",
    [
        "Response required by: ________",
        "Response date: 25 Mar 2026",  # the day COMPANY answered, on many forms
        "Delivery due date: 25 Mar 2026",
        "The lining is as required by clause 4.2 of 25 Mar 2026",
        "Response required by: ____ Issued: 01 Mar 2026",
        "Date: 01 Mar 2026",
        "No response required by 25 Mar 2026",
    ],
)
def test_no_deadline_is_made_up(line):
    said = _line(_mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form(line)}))
    assert (said["deadline"], said["deadline_state"], said["deadline_note"]) == (None, "none", "Not stated in the form")


def test_a_query_with_no_readable_form_says_that():
    assert _line(_mail("m1", "2026-03-01T08:00:00Z"))["deadline_note"] == "No form could be read"


def test_a_word_form_gives_its_date_from_the_box_beside_or_under_the_label_and_from_its_date_box():
    head = _p(f"Code: {PRE}CFC-00901")
    beside = _table(["Date issued", "01 Mar 2026", "Response required by", "", "25 Mar 2026"])
    under = _table(["Date issued", "Response required by"], ["01 Mar 2026", "25 Mar 2026"])
    boxed = _table(["Required response date", '<w:sdt><w:sdtPr><w:date w:fullDate="2026-04-03T00:00:00Z"/></w:sdtPr><w:sdtContent>' + _p("03/04/2026") + "</w:sdtContent></w:sdt>"])
    empty = _table(["Required response date", ""], ["Date issued", "01 Mar 2026"])
    assert [d["dates"] for d in I.dates_in_word(_word(head + beside))] == [["2026-03-25"]]
    assert [d["dates"] for d in I.dates_in_word(_word(head + under))] == [["2026-03-25"]]
    assert I.dates_in_word(_word(head + boxed)) == [{"dates": ["2026-04-03"], "why": None}]
    assert I.dates_in_word(_word(head + empty)) == []


def test_the_word_file_settles_what_its_pdf_leaves_open():
    boxed = _p(f"Code: {PRE}CFC-00901") + _table(["Response required by", "3 April 2026"])
    q = _mail("m1", "2026-03-01T08:00:00Z", files={"a.docx": _word(boxed), "a.pdf": _form("Response required by: 03/04/2026")})
    assert (_line(q)["deadline"], _line(q)["deadline_state"]) == ("2026-04-03", "form")


def test_a_date_in_an_enclosure_is_not_the_forms():
    files = {"form.pdf": _form("Response required by: 25 Mar 2026"), "spec.pdf": _pdf(["Invented specification\nDue date: 30 Apr 2026"])}
    assert _line(_mail("m1", "2026-03-01T08:00:00Z", files=files))["deadline"] == "2026-03-25"


def test_a_date_from_a_scan_is_asked_about():
    files = [{"filename": "a.pdf", "at": datetime(2026, 3, 1, tzinfo=UTC), "numbers": [], "has_text": True, "dates": [{"dates": ["2026-03-25"], "why": None, "scan": True}]}]
    assert I.from_form(None, files) == {"date": "2026-03-25", "state": "uncertain", "why": "scan"}


def test_days_are_counted_in_saudi_days_and_an_answered_query_is_never_late():
    late = _mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form("Response required by: 08 Mar 2026")})
    assert _line(late)["days_left"] == -2
    for status in ("sent", "awaiting_confirmation", "resolved", "cancelled"):
        _set(late, status=status)
        assert _line(late)["days_left"] is None
    today = _mail("m2", "2026-03-01T08:00:00Z", "CFC-00902", files={"b.pdf": _form("Response required by: 10 Mar 2026", "CFC-00902")})
    assert _line(today)["days_left"] == 0


# ---------------------------------------------------------------------------------------------------------------- a person decides


def test_a_person_confirms_corrects_and_takes_back(monkeypatch):
    q = _mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form("Response required by: 03/04/2026")})
    assert I.set_deadline(q, "2026-04-03", "u1", True, True)
    line = _line(q)
    assert (line["deadline"], line["deadline_state"], line["days_left"]) == ("2026-04-03", "confirmed", 24)
    with db.connect() as conn:
        event = conn.execute("SELECT event, actor_user_id, detail FROM query_events WHERE query_id=? ORDER BY id DESC LIMIT 1", (q,)).fetchone()
    assert tuple(event) == ("deadline_confirmed", "u1", None)
    with pytest.raises(ValueError):
        I.set_deadline(q, "2026-02-31", "u1", True, True)
    assert I.set_deadline(q, None, "u1", True, True) and _line(q)["deadline_state"] == "uncertain"


def test_a_later_form_with_another_date_asks_again():
    q = _mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form("Response required by: 25 Mar 2026")})
    I.set_deadline(q, "2026-03-25", "u1", True, True)
    with db.connect() as conn:
        conn.execute("UPDATE query_deadline_confirmed SET confirmed_at='2026-03-02T08:00:00Z'")
    _mail("m2", "2026-03-05T08:00:00Z", files={"b.pdf": _form("Response required by: 30 Mar 2026")})
    line = _line(q)
    assert (line["deadline"], line["deadline_state"]) == ("2026-03-30", "uncertain") and "2026-03-25" in line["deadline_note"]


def test_only_a_person_who_sees_the_query_may_set_it():
    with db.connect() as conn:
        conn.execute("INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES ('u2','two@example.test','Two','-','x')")
    q = _mail("m1", "2026-03-01T08:00:00Z")
    assert not I.set_deadline(q, "2026-03-25", "u2", False, False)
    assert I.set_deadline(q, "2026-03-25", "u1", False, False)


def test_a_date_from_a_file_the_person_may_not_open_is_not_told():
    q = _mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form("Response required by: 25 Mar 2026")})
    line = _line(q, frozenset())
    assert (line["deadline"], line["deadline_state"], line["deadline_note"]) == (None, "none", "In a file you cannot open")


# ---------------------------------------------------------------------------------------------------------------- the status

REPLY = {"id": "d1"}


@pytest.mark.parametrize(
    ("status", "draft", "sends", "words"),
    [
        ("received", None, [], "In progress"),
        ("drafting", None, [], "In progress"),
        ("drafting", REPLY, [], "Draft"),
        ("changes_requested", REPLY, [], "Draft"),
        ("awaiting_review", REPLY, [], "Awaiting approval"),
        ("awaiting_review", None, [], "In progress"),
        ("approved", REPLY, [], "Approved"),
        ("approved", REPLY, [{"is_test": 1, "state": "sent", "draft_id": "d1"}], "Approved"),
        ("approved", REPLY, [{"is_test": 1, "state": "failed", "draft_id": "d1"}], "Approved"),
        ("approved", REPLY, [{"is_test": 0, "state": "sent", "draft_id": "d1"}], "Sent"),
        ("approved", REPLY, [{"is_test": 0, "state": "sent", "draft_id": "d0"}], "Approved"),  # an earlier reply went out, not this one
        ("approved", REPLY, [{"is_test": 0, "state": "failed", "draft_id": "d1"}], "Failed"),
        ("triage", REPLY, [{"is_test": 0, "state": "sent", "draft_id": "d1"}], "Draft"),  # a later mail opened it again
        ("send_pending", REPLY, [], "Approved"),
        ("sent", REPLY, [], "Sent"),
        ("awaiting_confirmation", REPLY, [], "Sent"),
        ("failed", REPLY, [], "Failed"),
        ("resolved", REPLY, [{"is_test": 0, "state": "sent", "draft_id": "d1"}], "Closed"),
        ("duplicate", None, [], "Closed"),
        ("cancelled", None, [], "Closed"),
    ],
)
def test_the_status_words(status, draft, sends, words):
    assert I.delivery_status({"status": status}, draft, sends) == words


def test_the_next_action_is_one_plain_step():
    step = lambda status, word, deadline="form", **more: I.next_action({"status": status, **more}, word, deadline)  # noqa: E731
    assert step("drafting", "In progress") == "Wait for the draft"
    assert step("drafting", "In progress", "uncertain") == "Confirm the deadline"
    assert step("drafting", "In progress", waiting_on_person=True) == "Write the reply"
    assert step("awaiting_review", "Awaiting approval", "uncertain") == "Read the reply and check it"
    assert step("approved", "Approved") == "Prepare the email and send it"
    assert step("sent", "Sent", "uncertain") == "Nothing to do"
    # the question was changed after the reply: "Finish the reply" named a reply that the page does not show (28 Dec 2026)
    for stored, word in (("drafting", "Draft"), ("awaiting_review", "Awaiting approval"), ("changes_requested", "Draft")):
        assert I.next_action({"status": stored, "waiting_on_person": stored == "drafting"}, word, "form", True) == I.QUESTION_CHANGED
    assert I.next_action({"status": "drafting"}, "Draft", "form", True) == "Wait for the new reply"  # a job runs: nothing for a person
    assert I.next_action({"status": "approved"}, "Approved", "form", True) == "Prepare the email and send it"


# ---------------------------------------------------------------------------------------------------------------- the route


def _client(monkeypatch):
    from app.main import app

    return TestClient(app, base_url="http://testserver")


def test_twenty_forms_of_one_day_all_stand_under_it_and_the_list_asks_the_database_the_same_few_times(monkeypatch):
    for n in range(20):
        _mail(f"m{n}", f"2026-03-10T0{n % 9}:00:00Z", f"CFC-009{n:02d}")
    old = _mail("old", "2026-03-01T08:00:00Z", "TQ-00950")
    _mail("again", "2026-03-10T06:00:00Z", "TQ-00950")
    body = _client(monkeypatch).get("/api/technical-queries").json()
    assert body["today"] == "2026-03-10" and len(body["items"]) == 21
    assert [i["inbox"]["day"] for i in body["items"]] == ["2026-03-10"] * 21
    assert [i["id"] for i in body["items"] if i["inbox"]["follow_up_at"]] == [old]

    asked = []
    with db.connect() as conn:
        rows = tq.list_queries("u1", True, True)
        conn.set_trace_callback(asked.append)
        I.describe(conn, rows)
        few = len(asked)
        asked.clear()
        I.describe(conn, rows[:1])
        conn.set_trace_callback(None)
    assert few == len(asked) <= 8


def test_the_route_saves_a_deadline_and_the_opened_query_says_the_same(monkeypatch):
    q = _mail("m1", "2026-03-01T08:00:00Z")
    client = _client(monkeypatch)
    saved = client.put(f"/api/technical-queries/{q}/deadline", json={"deadline": "2026-03-12"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["inbox"]["days_left"] == 2 and saved.json()["due_at"] == "2026-03-12"
    assert client.get(f"/api/technical-queries/{q}").json()["inbox"]["deadline_state"] == "confirmed"
    assert client.put(f"/api/technical-queries/{q}/deadline", json={"deadline": "12/03/2026"}).status_code == 422
    assert client.put("/api/technical-queries/none/deadline", json={"deadline": None}).status_code == 404


def test_another_person_gets_neither_the_row_nor_a_date_from_a_file_they_may_not_open(monkeypatch):
    from app import access
    from app.main import app

    with db.connect() as conn:
        conn.execute("INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES ('u2','two@example.test','Two','-','x')")
    q = _mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form("Response required by: 25 Mar 2026")})
    assert _line(q)["deadline"] == "2026-03-25"
    person = lambda uid: access.AccessScope(user_id=uid, capabilities=frozenset(), allowed_document_ids=frozenset(), unrestricted=False)  # noqa: E731
    client = _client(monkeypatch)
    try:
        app.dependency_overrides[access.current_scope] = lambda: person("u2")
        assert client.get("/api/technical-queries").json()["items"] == []
        assert client.put(f"/api/technical-queries/{q}/deadline", json={"deadline": "2026-03-12"}).status_code == 404
        app.dependency_overrides[access.current_scope] = lambda: person("u1")  # the owner of the query, without the file
        mine = client.get("/api/technical-queries").json()["items"][0]["inbox"]
        assert (mine["deadline"], mine["deadline_note"]) == (None, "In a file you cannot open")
        app.dependency_overrides[access.current_scope] = lambda: person(None)
        assert client.put(f"/api/technical-queries/{q}/deadline", json={"deadline": "2026-03-12"}).status_code in (401, 403)
    finally:
        app.dependency_overrides.clear()


def test_a_file_is_read_once_and_again_only_when_there_is_more_to_read(monkeypatch):
    q = _mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form("Response required by: 25 Mar 2026")})
    with db.connect() as conn:
        ids = [r[0] for r in conn.execute("SELECT document_id FROM query_attachments")]
    waiting = tq.list_queries("u1", True, True)
    with db.connect() as conn:
        assert I.describe(conn, waiting)[q]["deadline_state"] == "reading"
    assert (I.read_waiting(ids), I.read_waiting(ids)) == (1, 0)
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status='failed'")
    assert I.read_waiting(ids) == 1


def test_a_date_that_had_passed_when_the_mail_came_is_overdue_and_a_reminder_keeps_it_so():
    q = _mail("m1", "2026-03-01T08:00:00Z", files={"a.pdf": _form("Response required by: 25 Feb 2026")})
    line = _line(q)
    assert (line["deadline"], line["deadline_state"], line["deadline_note"]) == ("2026-02-25", "form", I.NOTES["late"]) and line["days_left"] < 0
    at = lambda day: datetime(2026, 3, day, tzinfo=UTC)  # noqa: E731
    one = {"filename": "a.pdf", "numbers": [], "has_text": True, "dates": [{"dates": ["2026-03-05"], "why": None}]}
    assert I.from_form(None, [{**one, "at": at(1)}, {**one, "at": at(9)}]) == {"date": "2026-03-05", "state": "form", "why": None}


@pytest.mark.parametrize("own", [{"has_text": False}, {"has_text": False, "filename": "CFC-00901.pdf"}])
def test_an_enclosures_date_is_never_sure_when_the_form_itself_was_not_read(own):
    came = datetime(2026, 3, 1, tzinfo=UTC)
    form = {"filename": "the form.pdf", "at": came, "numbers": [], "dates": [], **own}
    enclosure = {"filename": "spec.pdf", "at": came, "numbers": [], "has_text": True, "dates": [{"dates": ["2026-04-30"], "why": None}]}
    assert I.from_form("CFC-00901", [form, enclosure])["why"] == "not_own"
    row = {"ref_key": "CFC-00901", "due_at": None}
    assert I._deadline(row, [form, enclosure], None, waiting=True, hidden=False)["state"] == "reading"
    assert I._deadline(row, [form, enclosure], None, waiting=False, hidden=True)["state"] == "uncertain"


def test_a_deadline_of_an_impossible_year_is_refused():
    with pytest.raises(ValueError, match="2000 and 2099"):
        I.set_deadline("q", "0026-03-01", "u1", True, True)

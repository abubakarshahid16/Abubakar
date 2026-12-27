"""Letters from the PDF file to what the page gets, in the STARTED app, and again after a restart (28 Dec 2026).

A repair of a query passed its own test and did nothing in the app, because a step at the start undid it. So here the files are real PDFs, loaded
as a person loads them, read by the app's own reader, and the page is asked over HTTP before and after a second start. Only the AI is played.
Everything is invented."""

from __future__ import annotations

import io
import json
import time
from contextlib import contextmanager
from datetime import date

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import (
    db,
    gmail_sync,
    letter_reply,
    letter_reply_checks,
    letter_vendors,
    letters,
)
from app.main import app
from tests.test_letter_reader import MINE, _in, _out
from tests.test_letter_reply import (  # noqa: F401 - the fixtures and the played AI
    KEY,
    OURS,
    _done,
    _point,
    _said,
    _source,
    ai,
    second,
)
from tests.test_letter_vendors import BEHIND, ITEM
from tests.test_letters import _log
from tests.test_tq_g_feature_off import storage  # noqa: F401 - the database fixture

CLAUSE = "7.1.9 The CONTRACTOR shall send the pump data sheets before the order is placed.\nCOMPANY reviews them within 11 working days."
WORDS = "These are the companies that COMPANY accepts for the works. The CONTRACTOR buys each item from one of the companies named for it."
#: The letter's own number stands under a "Ref" of another one, nine letters are named on nine lines, and two attachments are listed.
LETTER = (
    f"Date: 4 November 2031\nRef: {MINE}00014\nLetter No: {MINE}00015\nReference:\n"
    + "\n".join(f"{n}. {MINE}000{n}, dated 4 October 2031" for n in range(5, 14))
    + "\nAttention: Invented Person\nSubject: REQUEST FOR PUMP DATA SHEETS\nDear Sir,\nPlease send the pump data sheets and accept this maker:\n"
    + f"9COM/KM: {ITEM}/24.99\n4321 NORTHLAKE HEATERS LTD\nYours faithfully,\nInvented Name\n"
    + "Attachment(s): 1. Curve 4711-22\n2. Data sheet, pump\nReply required: Yes\nReply date: At the Earliest\nPage 1 of 1\n"
)
FIRST = "COMPANY agrees when CONTRACTOR sends the pump data sheets first. [S1]"


def _pdf(text: str) -> bytes:
    doc = pymupdf.open()
    lines = text.split("\n")
    for start in range(0, len(lines), 60):
        page = doc.new_page()
        for n, line in enumerate(lines[start : start + 60]):
            page.insert_text((50, 40 + 12 * n), line, fontsize=8)
    return doc.tobytes()


@contextmanager
def _app():
    """The app as it is started on the Mac, all its start steps included; nothing the last start kept in memory is there."""
    letter_reply._queue.clear()
    letter_reply._failed.clear()
    with TestClient(app) as page:
        yield page
        _done()


def _load(page, name: str, text: str | bytes) -> str:
    """One file, loaded and read by the app itself; its id."""
    data = text if isinstance(text, bytes) else _pdf(text)
    assert page.post("/api/letters/files", files={"file": (name, io.BytesIO(data))}).json()["state"] == "loaded"
    return _ready(name)


def _ready(name: str) -> str:
    until = time.monotonic() + 40
    while time.monotonic() < until:
        row = db.connect().execute("SELECT id, status, claimed_by FROM documents WHERE filename=?", (name,)).fetchone()
        if row and row["status"] == "ready" and row["claimed_by"] is None:  # the reading line has let go of it: its last steps come after "ready"
            return row["id"]
        time.sleep(0.05)
    raise AssertionError(f"{name} was not read: {row and row['status']}")


def _being_read(conn, *papers: str) -> None:
    """Not read yet, and in another line's hands: the app's own line would take a paper that is only marked and read it to the end."""
    for x in papers:
        conn.execute("UPDATE documents SET status='processing', claimed_by='another line', claimed_at='2099-01-01T00:00:00Z' WHERE id=?", (x,))


def _paper(name: str, text: str) -> str:
    from app import letter_mail

    assert letter_mail.store(name, _pdf(text), None, None)[0]
    return _ready(name)


def _write(page, letter=KEY, remark=None) -> dict:
    assert page.post(f"/api/letters/{letter}/draft", json={"remark": remark}).status_code == 200
    _done()
    return _text(page, letter)


def _text(page, letter=KEY) -> dict:
    got = page.get(f"/api/letters/{letter}/draft").json()
    assert got["failed"] is None and got["text"]
    return got["text"]


def _row(page, letter=KEY) -> dict:
    return next(r for r in page.get("/api/letters").json()["rows"] if r["letter"] == letter)


def _has(text: dict, *words: str) -> bool:
    return any(all(w in fault for w in words) for fault in text["faults"])


@pytest.fixture(autouse=True)
def switched_on(storage, monkeypatch):  # noqa: F811, ARG001 - the database first
    from app.config import settings

    for name in ("aim_mcp_host_enabled", "technical_query_mcp_enabled", "technical_queries_enabled"):
        monkeypatch.setattr(settings, name, True)
    monkeypatch.setattr(letter_reply, "_worker", None)
    monkeypatch.setattr(letter_reply, "_now", None)
    monkeypatch.setattr("app.technical_query_inbox.today", lambda: date(2031, 12, 20))
    yield
    _done()


def test_every_warning_reaches_the_page_and_outlives_a_restart(ai, second):  # noqa: F811, ARG001
    with _app() as page:
        contract = _paper("Invented Schedule B.pdf", CLAUSE)
        _paper("Invented vendors.pdf", f"{WORDS}\n{BEHIND}")
        late = _paper("Invented Schedule Z.pdf", "Invented words that nobody has read yet.")
        twelve = _load(page, f"{MINE}00012.pdf", _in("00012", dated="October 1st, 2031", subject="AN EARLIER REQUEST"))
        _load(page, f"{MINE}00015.pdf", LETTER)
        for name in ("Paint list", "Gate pass"):  # two files, and not the two listed
            _load(page, f"{MINE}00015 {name}.pdf", f"Invented {name}.")
        gmail_sync.read_letters()  # as every round of the mail does
        row = _row(page)
        assert row["subject"] == "REQUEST FOR PUMP DATA SHEETS" and len(json.loads(_facts(KEY))["answers"]) >= 9  # L9
        with db.connect() as conn:
            _being_read(conn, twelve, late)
            conn.execute("INSERT INTO document_classification(document_id, document_role, suggested_by) VALUES (?, 'CONTRACT_DOCUMENT', 'rule')"
                         " ON CONFLICT(document_id) DO UPDATE SET document_role='CONTRACT_DOCUMENT'", (late,))  # fmt: skip
        source = [_source(doc=contract)]
        ai[1][:] = [
            _said(f"{FIRST} COMPANY keeps its right to suspend the work.", sources=source),
            json.dumps([_point(document_id=contract)]),
            _said(f"{FIRST} Clause 9.9 of Schedule Z was not found in the contract documents held.\n\n2. COMPANY pays the invoice in full within 7 days.",
                  sources=source, notes=["COMPANY must decide whether the visit goes on."]),
        ]  # fmt: skip
        text = _write(page)
    assert "WHERE THE VENDOR LISTS HELD" in ai[0][0][1] and any(x.startswith("- page") and "NORTHLAKE" in x for x in ai[0][0][1].split("\n"))
    with _app() as page:
        gmail_sync.read_letters()
        again = _text(page)
        assert _row(page)["draft"] == "written"
    assert again == text  # no step at the start takes anything away
    assert _has(again, letter_reply_checks.NO_SOURCE, "in full within 7 days")  # L1
    assert _has(again, "right to suspend")  # L2
    assert _has(again, "was not found", "Invented Schedule Z.pdf")  # L5
    assert _has(again, "held, but the AI could not read them", "00012")  # L6
    assert _has(again, letter_reply_checks.NOTE_DECIDES, "the visit goes on")  # L8
    assert _has(again, "Curve 4711-22", "Data sheet, pump")  # L11
    assert _has(again, letter_vendors.UNOPENED[:28], "Invented vendors.pdf")  # the vendor lists


def _facts(letter: str) -> str:
    return db.connect().execute("SELECT facts FROM letter_files WHERE letter=? AND is_letter=1", (letter,)).fetchone()[0]


def test_a_later_file_or_letter_marks_a_written_text_after_a_restart_and_a_persons_words_stay(ai):  # noqa: F811
    with _app() as page:
        contract = _paper("Invented Schedule B.pdf", CLAUSE)
        _load(page, f"{MINE}00015.pdf", _in())
        other = _load(page, f"{MINE}00005.pdf", _in("00005", subject="ANOTHER MATTER", dated="October 1st, 2031"))
        page.post("/api/letters/read")
        ai[1][:] = [_said(sources=[_source(doc=contract)], decide=["Send it? If yes: so."])]
        text = _write(page)
        mine = {"version": text["version"], "subject": "S", "references": [], "letter": "A person's words. [S1]"}
        text = page.put(f"/api/letters/{KEY}/draft", json=mine).json()["text"]
        tick = {"version": text["version"], "settled": True, "points_key": text["points_key"]}
        _load(page, f"{MINE}00015 copy.pdf", _in() + "\n ")
        _load(page, f"{MINE}00016.pdf", _in("00016", dated="December 12th, 2031"))
    with _app() as page:
        gmail_sync.read_letters()
        now = _text(page)
        assert now["letter"].startswith("A person's words") and _row(page)["draft"] == "written"  # L3
        assert _has(now, "wrote again on this matter", "00016")  # L4
        refused = page.post(f"/api/letters/{KEY}/draft/approve", json=tick)
        assert refused.status_code == 409 and "Something new" in refused.text  # L10
        assert page.post(f"/api/letters/{KEY}/draft/approve", json={**tick, "points_key": now["points_key"]}).json()["text"]["approved_at"]
        with db.connect() as conn:
            _being_read(conn, other)
        ai[0].clear()
        _write(page, remark="Shorter.")
        assert "A person's words" in ai[0][0][1]  # L7


def test_the_check_of_our_own_letter_and_a_log_that_says_sent_outlive_a_restart(ai):  # noqa: F811, ARG001
    with _app() as page:
        _paper("Invented Schedule B.pdf", CLAUSE)
        _load(page, f"{MINE}00015.pdf", _in())
        _load(page, "XYZ-AB-PKG9-L-0014-31.pdf", _out())
        page.post("/api/letters/read")
        _write(page, OURS)
        for state in ("Under sign", "Signed and sent"):
            line = ("XYZ-AB-PKG9-L-0014-31", date(2031, 12, 9), f"{MINE}00015", "Reply", "No", None, "AB", None, None, state)
            assert page.post("/api/letters/files", files={"file": ("log.xlsx", io.BytesIO(_log(line)))}).json()["state"] == "log"
            assert (_row(page)["state"] == letters.WRITTEN) == (state == "Under sign")
    with _app() as page:
        gmail_sync.read_letters()
        assert letter_reply.ONE_READING in _text(page, OURS)["notes"]  # L12
        assert _row(page)["state"] != letters.WRITTEN  # L12: sent, so it does not wait for a signature


def test_a_letter_read_by_an_older_reader_is_read_again_in_the_started_app():
    """A better reader helps the letters already held only when they are read again."""
    with _app() as page:
        _load(page, f"{MINE}00015.pdf", LETTER)
        page.post("/api/letters/read")
        good = _facts(KEY)
        with db.connect() as conn:
            conn.execute("UPDATE letter_files SET reader=?, facts=json_set(facts,'$.answers',json('[]'))", (letters.READER - 1,))
    with _app():
        gmail_sync.read_letters()
        assert _facts(KEY) == good

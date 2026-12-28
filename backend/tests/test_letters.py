"""The letters list (owner, 25 Dec 2026): own tables, tracked only, linked to its replies, and TQ/CFC untouched. Everything here is invented."""

from __future__ import annotations

import io
from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from starlette.datastructures import UploadFile

from app import access, db, letter_log, letter_reader, letter_stages, letters
from app import technical_queries as tq
from app.api import letters as api
from tests.test_letter_reader import MINE, _in, _out
from tests.test_tq_g_feature_off import (
    on,
    storage,  # noqa: F401 - the autouse database fixture
)

TODAY = date(2031, 12, 20)
ALL = access.unrestricted_scope
A = "99001-ABCDE-XYZ-L-"
B = "XYZ-AB-PKG9-L-"


def _paper(doc: str, filename: str, text: str, status: str = "ready") -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) VALUES (?,?,?,1,'x',?,'2031-12-01')",
            (doc, filename, doc, status),
        )
        conn.execute(
            "INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,1,?,?,0)",
            (doc, text, len(text)),
        )


def _log(*lines: tuple, sheet: str = "IN") -> bytes:
    book = Workbook()
    ws = book.active
    ws.title = sheet
    ws.append(
        [
            "SR",
            " Letter No.",
            "Date",
            "Reference",
            "Subject",
            "Reply Required ",
            "Due Date",
            "Action By",
            "Reply Reference No.",
            "Date",
            "Status",
        ]
    )
    for n, line in enumerate(lines, 1):
        ws.append([n, *line])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _row(letter: str, scope=None) -> dict:
    return next(
        r
        for r in letters.overview(scope or ALL(), TODAY)["rows"]
        if r["letter"] == letter
    )


def test_every_round_asks_whether_a_new_letter_is_closed(monkeypatch):
    rounds = []
    monkeypatch.setattr("app.admin_only_papers.close_new_letters", lambda: rounds.append(1))
    _paper("d1", f"7_{MINE}00015.pdf", _in(by="14th December 2031"))
    assert (letters.read_files(), letters.read_files(), len(rounds)) == (1, 0, 2)


def test_a_letter_and_a_printed_reply_are_linked_but_only_a_person_makes_it_answered():
    _paper("d1", f"7_{MINE}00015.pdf", _in(by="14th December 2031"))
    _paper("d2", "8_XYZ-AB-PKG9-L-0014-31.pdf", _out())
    assert letters.read_files() == 2 and letters.read_files() == 0
    row = _row(A + "15")
    assert (row["side"], row["state"], row["days_late"], row["due_from"]) == (
        "in",
        letters.CONFIRM,
        6,
        "the letter asks for it",
    )
    assert [r["letter"] for r in row["replies"]] == [B + "14-31"]
    letters.link(A + "15", B + "14-31", True, "u1")
    row = _row(A + "15")
    assert (row["state"], row["days_late"]) == (letters.ANSWERED, 0)
    letters.link(A + "15", B + "14-31", False, "u1")
    assert _row(A + "15")["state"] == letters.OPEN
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM letter_history").fetchone()[0] == 2


def test_a_written_reply_is_neither_our_work_nor_an_answer():
    _paper("d1", f"{MINE}00015.pdf", _in())
    letters.read_files()
    rows, left = letter_log.read(
        _log(
            (
                B + "0014-31",
                date(2031, 12, 9),
                MINE + "15".zfill(5),
                "Reply",
                "No",
                None,
                "AB",
                None,
                None,
                "Under sign",
            )
        )
    )
    letters.load_log(rows, "u1")
    assert left == 0 and _row(A + "15")["state"] == letters.WRITTEN
    assert letters.overview(ALL(), TODAY)["late"] == 0  # not writing work of ours
    rows, _ = letter_log.read(
        _log(
            (
                B + "0014-31",
                date(2031, 12, 9),
                MINE + "00015",
                "Reply",
                "No",
                None,
                "AB",
                None,
                None,
                "Closed",
            )
        )
    )
    letters.load_log(rows, "u1")
    assert _row(A + "15")["state"] == letters.ANSWERED


def test_the_log_gives_its_own_due_date_and_what_does_not_fit_is_listed():
    _paper("d1", f"{MINE}00018.pdf", _in(number="00018"))
    _paper(
        "d2", f"{MINE}00018_again.pdf", _in(number="00018", subject="ANOTHER MATTER")
    )
    _paper("d3", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    rows, left = letter_log.read(
        _log(
            (
                MINE + "0015",
                date(2031, 11, 4),
                None,
                "PUMPS",
                "Yes",
                date(2031, 11, 14),
                "AB/CD",
                None,
                None,
                "Open",
            ),
            (
                "IND-7-31",
                date(2031, 11, 4),
                None,
                "OTHER",
                "Yes",
                None,
                None,
                None,
                None,
                "Open",
            ),
            (
                MINE + "0016",
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            ),  # numbered ahead: no letter yet
        )
    )
    letters.load_log(rows, "u1")
    got = letters.overview(ALL(), TODAY)
    row = _row(A + "15")
    assert left == 1
    assert row["person_from_log"] is True
    assert (row["due_from"], row["person"], row["document_id"]) == (
        "your log",
        "AB/CD",
        None,
    )
    # the printed proposal of 0014 names letter 15
    assert row["state"] == letters.CONFIRM and row["days_late"] == 36
    assert got["problems"]["no_file"] == [A + "15"]
    assert got["problems"]["number_missing"] == [A + "16", A + "17"]
    assert got["problems"]["used_twice"] == [A + "18"]
    assert A + "18" in got["problems"]["not_in_log"]


def test_the_senders_own_later_letter_is_a_reminder_and_no_answer():
    rows, _ = letter_log.read(
        _log(
            (
                MINE + "00015",
                None,
                None,
                "PUMPS",
                "Yes",
                None,
                None,
                None,
                None,
                "Open",
            ),
            (
                MINE + "00016",
                None,
                MINE + "00015",
                "PUMPS AGAIN",
                "Yes",
                None,
                None,
                None,
                None,
                "Open",
            ),
        )
    )
    letters.load_log(rows, "u1")
    row = _row(A + "15")
    assert (row["state"], row["replies"]) == (letters.OPEN, [])


def test_a_reply_date_before_the_letters_own_date_makes_nothing_late():
    _paper("d1", f"{MINE}00015.pdf", _in())
    letters.read_files()
    dated = date.fromisoformat(_row(A + "15")["dated"])
    for due, doubt, late in (
        (dated - timedelta(days=7), True, 0),
        (dated, False, (TODAY - dated).days),
    ):
        rows, _ = letter_log.read(
            _log(
                (
                    MINE + "00015",
                    None,
                    None,
                    "PUMPS",
                    "Yes",
                    due,
                    None,
                    None,
                    None,
                    "Open",
                )
            )
        )
        letters.load_log(rows, "u1")
        row, got = _row(A + "15"), letters.overview(ALL(), TODAY)
        assert (row["due_doubt"], row["days_late"], got["late"]) == (
            doubt,
            late,
            int(late > 0),
        )
        assert got["problems"]["due_before_dated"] == ([A + "15"] if doubt else [])


def test_an_attachment_is_no_letter_of_its_own():
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d2", f"{MINE}00015_Attachment_1.pdf", "A table of invented pumps.")
    letters.read_files()
    row = _row(A + "15")
    assert (
        row["document_id"],
        row["attachments"],
        len(letters.overview(ALL(), TODAY)["rows"]),
    ) == ("d1", 1, 1)


def test_a_person_sets_the_kind_and_the_name_and_takes_them_back():
    _paper("d1", f"{MINE}00015.pdf", _in(body="Contractor reserves its rights."))
    letters.read_files()
    assert _row(A + "15")["kind"] == "contract"
    letters.choose(A + "15", "u1", person="  Invented   Person ")
    letters.choose(A + "15", "u1", kind="technical")
    row = _row(A + "15")
    assert row["person_from_log"] is False
    assert (row["kind"], row["kind_by_person"], row["person"]) == (
        "technical",
        True,
        "Invented Person",
    )
    letters.choose(A + "15", "u1", kind="")
    assert (_row(A + "15")["kind"], _row(A + "15")["person"]) == (
        "contract",
        "Invented Person",
    )
    with pytest.raises(ValueError):
        letters.choose(A + "15", "u1", kind="nonsense")
    with pytest.raises(LookupError):
        letters.choose(A + "999", "u1", kind="technical")


def test_a_letter_the_caller_may_not_open_is_counted_and_never_named():
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d2", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    letters.load_log(
        letter_log.read(
            _log(
                (
                    MINE + "00017",
                    None,
                    None,
                    "SECRET MATTER",
                    "Yes",
                    None,
                    None,
                    None,
                    None,
                    "Open",
                )
            )
        )[0],
        "u1",
    )
    got = letters.overview(access.AccessScope("u2", frozenset({"d1"})), TODAY)
    assert [r["letter"] for r in got["rows"]] == [A + "15"]
    reply = got["rows"][0]["replies"][0]  # that there is one is said, which one is not
    assert (reply["reference"], reply["document_id"]) == (
        "A reply you may not open",
        None,
    )
    assert got["hidden"] == 2 and got["problems"] == {}
    assert "SECRET" not in str(got) and B not in str(got)


def test_where_a_letter_stands_is_the_same_for_everybody_who_may_open_it():
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d2", "XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    letters.link(A + "15", B + "14-31", True, "u1")
    for scope in (ALL(), access.AccessScope("u2", frozenset({"d1"}))):
        row = letters.overview(scope, TODAY)["rows"][-1]
        assert (row["letter"], row["state"], row["days_late"], row["side"]) == (
            A + "15",
            "Answered",
            0,
            "in",
        )


def test_an_administrator_reads_nothing_in_the_log_of_a_letter_whose_file_is_shut():
    _paper("d1", f"{MINE}00015.pdf", _in())
    letters.read_files()
    line = (MINE + "00015", None, None, "SECRET", "Yes", None, None, None, None, "Open")
    letters.load_log(letter_log.read(_log(line))[0], "u1")
    scope = access.AccessScope("u3", frozenset(), capabilities=frozenset({"admin"}))
    got = letters.overview(scope, TODAY)
    assert got["rows"] == [] and got["hidden"] == 1 and got["problems"]["no_file"] == []


@pytest.mark.parametrize(
    ("sent_on", "state"),
    [(date(2031, 12, 5), "Answered"), (None, "Reply found, to confirm")],
)
def test_a_reply_only_the_log_names_is_not_forgotten(sent_on, state):
    line = (MINE + "00015", None, None, "PUMPS", "Yes", date(2031, 11, 20), None)
    letters.load_log(
        letter_log.read(_log((*line, B + "0014-31", sent_on, "Open")))[0], "u1"
    )
    row = _row(A + "15")
    assert row["state"] == state and row["replies"][0]["reference"] == B + "14-31"


def test_a_file_nobody_could_read_yet_is_in_the_list_and_read_again_once_its_pictures_are(
    monkeypatch,
):
    on(monkeypatch)
    _paper("d0", f"{MINE}00014.pdf", _in("00014"))
    _paper("d1", f"{MINE}00015.pdf", "")
    _paper("d2", f"{MINE}00016.pdf", "", status="failed")
    letters.note_file("d2", f"{MINE}00016.pdf", "u1")
    letters.read_files()
    got = letters.overview(ALL(), TODAY)
    assert got["problems"]["not_read"] == [A + "15", A + "16"]
    assert letters.read_files() == 0  # not tried again at every round
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO page_ocr(document_id,page_no,text,char_count,engine,model,dpi,box_count,seconds,recognised_at,batch_no)"
            " VALUES ('d1',1,?,1,'x','x',1,1,1,'x',0)",
            (_in(),),
        )
    assert letters.read_files() == 1 and not _row(A + "15")["unread"]


def test_one_letter_that_breaks_the_reader_stops_no_other(monkeypatch):
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d2", f"{A}LTR-00016.pdf".replace("L-LTR", "LTR"), "BREAKS")
    real = letters.letter_reader.read
    monkeypatch.setattr(
        letters.letter_reader,
        "read",
        lambda text, name: 1 / 0 if text == "BREAKS" else real(text, name),
    )
    assert letters.read_files() == 2 and letters.read_files() == 0
    assert _row(A + "15")["subject"] and _row(A + "16")["unread"]


def test_a_letter_with_a_doubtful_date_is_never_late():
    _paper("d1", f"{MINE}00015.pdf", _in())
    letters.read_files()
    with db.connect() as conn:
        conn.execute(
            """UPDATE letter_files SET facts=json_set(facts,'$.date_doubt',json('true'),'$.reply_by','2030-12-01')"""
        )
    row = _row(A + "15")
    assert row["due_doubt"] and row["days_late"] == 0


def test_two_log_lines_of_one_letter_lose_nothing():
    first = (MINE + "00015", None, None, "PUMPS", "Yes", date(2031, 12, 1), "AB")
    again = (MINE + "00015", None, None, None, None, None, None)
    letters.load_log(
        letter_log.read(
            _log(
                (*first, B + "0014-31", None, "Open"),
                (*again, B + "0015-31", None, "Closed"),
            )
        )[0],
        "u1",
    )
    row = _row(A + "15")
    assert (row["subject"], row["log_status"], len(row["replies"])) == (
        "PUMPS",
        "Closed",
        2,
    )


def test_only_an_administrator_changes_anything_and_the_switch_closes_the_page(
    monkeypatch,
):
    scope = access.AccessScope("u2", frozenset())
    with pytest.raises(HTTPException) as off:
        api.read_letters(ALL())
    assert off.value.status_code == 404
    on(monkeypatch)
    for call in (
        lambda: api.read_letters(scope),
        lambda: api.put_letter(A + "15", api.ChoiceIn(kind="staff"), scope),
        lambda: api.put_letter_reply(
            A + "15", api.LinkIn(reply=B + "14-31", agreed=True), scope
        ),
        lambda: api.load_letter_file(
            UploadFile(io.BytesIO(b"x"), filename="a.pdf"), scope
        ),
    ):
        with pytest.raises(HTTPException) as no:
            call()
        assert no.value.status_code == 403


def test_loading_says_what_became_of_each_file(monkeypatch):
    on(monkeypatch)

    def load(name: str, data: bytes) -> dict:
        return api.load_letter_file(UploadFile(io.BytesIO(data), filename=name), ALL())

    assert load("letters.zip", b"PK")["state"] == "refused"
    assert "no letter number" in load("cv.pdf", b"%PDF-1.4")["words"]
    assert load("log.xlsx", b"not a workbook")["state"] == "refused"
    good = _log(
        (MINE + "00015", None, None, "PUMPS", "Yes", None, None, None, None, "Open")
    )
    assert load("log.xlsx", good) == {
        "filename": "log.xlsx",
        "state": "log",
        "words": "log read: 1 letter",
    }


def test_the_tq_and_cfc_list_does_not_change(monkeypatch):
    on(monkeypatch)
    with db.connect() as conn:
        before = "\n".join(conn.iterdump())
    _paper(
        "d1", f"{MINE}00015.pdf", _in(subject="REMINDER OF 99001-ABCDE-XYZ-TQ-00005")
    )
    letters.read_files()
    letters.overview(ALL(), TODAY)
    with db.connect() as conn:
        after = [
            x
            for x in conn.iterdump()
            if "letter" not in x
            and 'INTO "documents"' not in x
            and 'INTO "pages"' not in x
        ]
    assert not [
        x for x in after if ("technical_quer" in x or "query_" in x) and x not in before
    ]
    assert tq.list_queries(None, True, True) == []


def test_an_administrator_without_the_letter_itself_is_not_shown_it_through_its_annex():
    _paper("d31", f"{MINE}00031.pdf", _in())
    letters.read_files()
    _paper("annex", f"{MINE}00031 annex.pdf", "A table of pumps")
    letters.read_files()
    some = access.AccessScope(user_id="u9", allowed_document_ids=frozenset({"annex"}))
    assert letters.overview(some, TODAY)["rows"] == []


def test_the_documents_page_says_the_letters_own_number_subject_and_date_and_never_over_a_recorded_value():
    from app import document_register_list as register

    _paper("d31", f"{MINE}00031.pdf", _in())
    letters.read_files()
    scope = access.AccessScope(user_id="u1", allowed_document_ids=frozenset({"d31"}))
    letter = next(r for r in letters.overview(scope, TODAY)["rows"])
    row = register.all_rows(scope)[0]
    assert (row["number"], row["title"], row["date"]) == (letter["reference"], letter["subject"], letter["dated"])
    with db.connect() as conn:
        conn.execute("INSERT INTO document_classification(document_id, title, suggested_by) VALUES ('d31','A title an engineer wrote','u1')")
    assert register.all_rows(scope)[0]["title"] == "A title an engineer wrote"


def test_a_table_made_before_the_files_own_name_was_kept_gets_its_columns():
    with db.connect() as conn:
        conn.execute("DROP TABLE IF EXISTS letter_files")
        conn.execute(
            "CREATE TABLE letter_files (document_id TEXT PRIMARY KEY, letter TEXT, is_letter INTEGER NOT NULL DEFAULT 0, facts TEXT,"
            " reader INTEGER NOT NULL, read_at TEXT NOT NULL)"
        )
        letters.ensure(conn)
        assert {"name", "pictures"} <= {r["name"] for r in conn.execute("PRAGMA table_info(letter_files)")}


def test_a_letter_whose_file_failed_to_load_is_still_in_the_list():
    _paper("d30", f"{MINE}00030.pdf", _in("00030"))
    _paper("d31", f"{MINE}00031.pdf", "")
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status='failed' WHERE id='d31'")
    letters.read_files()
    assert [r["letter"] for r in letters.overview(access.unrestricted_scope(), TODAY)["rows"]] == [A + "30", A + "31"]


def _numbers() -> list[str]:
    return [r["letter"] for r in letters.overview(ALL(), TODAY)["rows"]]


def test_a_library_of_standards_and_drawings_holds_no_letter():
    _paper("s1", "ABCD-L-105 Piping limits.pdf", "ABCD-L-105\nSubject: Piping limits\nDate: 1 May 2030")
    _paper("s2", "31-ABCDEF-L-012.pdf", "31-ABCDEF-L-012\nSubject: Valves")
    _paper("d1", "77001-2003-NM-L-0101.pdf", "77001-2003-NM-L-0101\nSubject: Piping plan\nDate: 1 May 2030")  # a drawing with a number as long as a letter's
    _paper("d2", "77001-2003-NM-L-0102.pdf", "")  # and one that is only a picture
    letters.read_files()
    got = letters.overview(ALL(), TODAY)
    assert (got["rows"], got["counts"], got["late"], got["hidden"], got["waiting"]) == ([], {}, 0, 0, 0)
    drawings = ["77001-2003-NM-L-101", "77001-2003-NM-L-102"]
    assert got["problems"].pop("unsure") == drawings and not any(got["problems"].values())
    _paper("l1", f"{MINE}00015.pdf", _in())  # the first real letter brings none of them along
    letters.read_files()
    assert _numbers() == [A + "15"] and letters.overview(ALL(), TODAY)["problems"]["unsure"] == drawings


def test_what_an_earlier_reader_took_for_a_letter_is_gone_at_once():
    _paper("s1", "ABCD-L-105.pdf", "Piping limits")
    with db.connect() as conn:
        letters.ensure(conn)
        conn.execute("INSERT INTO letter_files(document_id,letter,is_letter,reader,read_at) VALUES ('s1','ABCD-L-105',0,2,'2031')")
    assert _numbers() == []
    letters.read_files()
    with db.connect() as conn:
        assert conn.execute("SELECT letter FROM letter_files").fetchone()["letter"] is None


def _status(doc: str, status: str) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status=? WHERE id=?", (status, doc))


def test_a_loaded_letter_is_counted_while_the_app_still_reads_it_and_then_joins_the_list(monkeypatch):
    on(monkeypatch)
    _paper("d15", f"{MINE}00015.pdf", _in())
    _paper("d17", f"{MINE}00017.pdf", _in("00017"))
    _paper("d16", f"{MINE}00016.pdf", _in("00016"), status="extracting")
    letters.note_file("d16", f"{MINE}00016.pdf", "u1")
    letters.read_files()
    got = letters.overview(ALL(), TODAY)
    assert _numbers() == [A + "17", A + "15"] and got["waiting"] == 1
    assert not any(got["problems"].values())  # neither missing nor unread: it is on its way
    # who may not open it learns only that there is one more
    for more in ({}, {"capabilities": frozenset({"admin"})}):
        other = letters.overview(access.AccessScope("u2", frozenset({"d15", "d17"}), **more), TODAY)
        assert (other["waiting"], other["hidden"]) == (0, 1) and A + "16" not in str(other)
    _status("d16", "ready")
    letters.read_files()
    assert len(_numbers()) == 3 and letters.overview(ALL(), TODAY)["waiting"] == 0


def test_a_letter_whose_reading_a_person_stopped_does_not_wait_for_ever(monkeypatch):
    on(monkeypatch)
    _paper("d15", f"{MINE}00015.pdf", _in())
    _paper("d16", f"{MINE}00016.pdf", "", status="stopped")
    letters.note_file("d16", f"{MINE}00016.pdf", "u1")
    letters.read_files()
    assert letters.overview(ALL(), TODAY)["waiting"] == 0 and _row(A + "16")["unread"]


@pytest.mark.parametrize("status", ["ready", "extracting"])
def test_a_reply_not_read_yet_stays_unnamed_to_who_may_not_open_it(monkeypatch, status):
    on(monkeypatch)
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d2", "XYZ-AB-PKG9-L-0014-31.pdf", "", status=status)
    letters.note_file("d2", "XYZ-AB-PKG9-L-0014-31.pdf", "u1")
    letters.read_files()
    letters.link(A + "15", B + "14-31", True, "u1")
    got = letters.overview(access.AccessScope("u2", frozenset({"d1"})), TODAY)
    assert got["rows"][0]["replies"][0]["reference"] == "A reply you may not open" and B not in str(got)


def test_a_file_that_only_has_a_letters_number_in_its_name_is_named_as_unsure_until_a_letter_of_its_series_is_read(monkeypatch):
    on(monkeypatch)
    _paper("d1", f"{MINE}00015.pdf", "")
    letters.note_file("d1", f"{MINE}00015.pdf", "u1")
    letters.read_files()
    got = letters.overview(ALL(), TODAY)
    assert (got["rows"], got["waiting"], got["problems"]["unsure"]) == ([], 0, [A + "15"])
    shut = access.AccessScope("u3", frozenset(), capabilities=frozenset({"admin"}))
    assert A not in str(letters.overview(shut, TODAY))
    _paper("d2", f"{MINE}00016.pdf", _in("00016"))
    letters.read_files()
    got = letters.overview(ALL(), TODAY)
    assert set(_numbers()) == {A + "15", A + "16"} and got["problems"]["unsure"] == []


def test_lines_and_mails_an_earlier_reader_kept_for_a_standard_are_passed_over(monkeypatch):
    on(monkeypatch)
    _paper("s1", "ABCD-L-105.pdf", _in())
    with db.connect() as conn:
        letters.ensure(conn)
        conn.execute("INSERT INTO letter_log(letter,facts,loaded_at) VALUES ('ABCD-L-106','{}','2031')")
        conn.execute("INSERT INTO letter_mail(mailbox_id,provider_message_id,letter,reference,left_out,raw_hash,raw_ref,kept_at)"
                     " VALUES ('m','1','ABCD-L-107','ABCD-L-107','[]','x','x','2031')")  # fmt: skip
        conn.execute("INSERT INTO letter_files(document_id,letter,is_letter,reader,read_at) VALUES ('s1','ABCD-L-105',0,2,'2031')")
    assert _numbers() == [] and letters.overview(ALL(), TODAY)["hidden"] == 0
    # the same file, now loaded under its letter's number, is that letter
    assert letters.note_file("s1", f"{MINE}00015.pdf", "u1") is None
    letters.read_files()
    assert _numbers() == [A + "15"]


@pytest.mark.parametrize("printed", ["99001-ABCDE-XYZ-L- 00015", "99001-ABCDE-XYZ-L-0OO15"])
def test_a_poor_scan_of_a_known_series_keeps_what_could_be_read(printed):
    page = _in(by="14th December 2031").replace(f"{MINE}00015", printed)
    _paper("d1", f"{MINE}00015.pdf", page)
    letters.read_files()
    assert _numbers() == []  # alone it proves no series
    _paper("d2", f"{MINE}00014.pdf", _in("00014"))
    letters.read_files()
    row = _row(A + "15")
    assert (row["days_late"], row["unread"], bool(row["subject"])) == (6, False, True)
    with db.connect() as conn:  # and the Documents page says the same
        shown = letters.for_register(conn, {"d1"})["d1"]
    assert (shown["number"][0], shown["title"][0]) == (row["reference"], row["subject"])


@pytest.mark.parametrize("status", ["ready", "extracting"])
def test_a_reply_a_person_confirms_answers_even_when_its_scan_says_nothing(monkeypatch, status):
    on(monkeypatch)
    _paper("d1", f"{MINE}00015.pdf", _in(by="14th December 2031"))
    _paper("d2", "XYZ-AB-PKG9-L-0014-31.pdf", "", status=status)
    letters.note_file("d2", "XYZ-AB-PKG9-L-0014-31.pdf", "u1")
    letters.read_files()
    letters.link(A + "15", B + "14-31", True, "u1")
    row = _row(A + "15")
    assert (row["state"], row["days_late"], row["replies"][0]["reference"]) == ("Answered", 0, B + "14-31")


def test_a_reply_the_log_names_is_never_said_to_be_shut_to_who_may_open_it(monkeypatch):
    on(monkeypatch)
    _paper("d2", "XYZ-AB-PKG9-L-0014-31.pdf", "")
    letters.note_file("d2", "XYZ-AB-PKG9-L-0014-31.pdf", "u1")
    letters.read_files()
    line = (MINE + "00015", None, None, "PUMPS", "Yes", None, None, B + "0014-31", date(2031, 12, 5), "Open")
    letters.load_log(letter_log.read(_log(line))[0], "u1")
    row = _row(A + "15")
    assert (row["state"], row["replies"][0]["reference"]) == ("Answered", B + "14-31")


def test_the_dashboard_counts_the_letters_as_their_own_page_does():
    from app import dashboard_brief

    def tiles() -> list[dict]:
        kinds = dashboard_brief.brief(ALL())["work"]["kinds"]
        return [k for k in kinds if k["id"] == "letter"]

    assert tiles() == []
    letters.load_log(
        letter_log.read(
            _log(
                (A + "00005", date(2020, 1, 1), "", "Widget", "Yes", date(2020, 1, 9)),
                (A + "00006", date(2020, 1, 1), "", "Gadget", "No", None),
            )
        )[0],
        "someone",
    )
    page = letters.overview(ALL(), TODAY)
    [got] = tiles()
    assert (got["total"], got["answer_wanted"], got["answer_late"], got["stages"]) == (
        len(page["rows"]),
        page["counts"][letters.OPEN],
        page["late"],
        None,
    )
    assert got["total"] == 2 and got["answer_wanted"] == 1 and got["answer_late"] == 1
    assert len(got["days"]) == 1 and got["days"][0] < 0


def test_a_found_reply_that_waits_for_a_yes_is_not_said_to_need_one_or_to_be_late(
    monkeypatch,
):
    from app import dashboard_brief

    held = {
        "rows": [
            {"state": letters.CONFIRM, "days_late": 36, "due": "2020-01-01", "due_doubt": False},
            {"state": letters.OPEN, "days_late": 0, "due": None, "due_doubt": False},
            {"state": letters.OPEN, "days_late": 0, "due": (TODAY + timedelta(days=4)).isoformat(), "due_doubt": False},
            {"state": letters.OPEN, "days_late": 0, "due": "2020-01-01", "due_doubt": True},
            {"state": letters.WRITTEN, "days_late": 3, "due": (TODAY - timedelta(days=3)).isoformat(), "due_doubt": False},
            # a letter of ours that is not signed yet: nobody waits for our answer to it
            {"side": letters.OUT, "state": letters.WRITTEN, "days_late": 0, "due": (TODAY + timedelta(days=2)).isoformat(), "due_doubt": False},
        ],
        "counts": {letters.CONFIRM: 1, letters.OPEN: 3, letters.WRITTEN: 2},
        "late": 1,
    }
    monkeypatch.setattr(letters, "overview", lambda scope, today: held)
    assert dashboard_brief._letters(ALL(), TODAY) == {
        "total": 6,
        "answer_wanted": 3,
        "answer_late": 0,
        # written and not sent: the contractor still waits
        "answer_written": 1,
        "answer_written_late": 1,
        # only an open letter with a sure date has a place on the chart
        "days": [4, -3],
    }


def test_of_two_copies_the_row_says_which_one_its_words_come_from():
    _paper("d1", f"7_{MINE}00015.pdf", _in(by="14th December 2031"))
    _paper("d2", f"8_{MINE}00015.pdf", _in(by="19th December 2031"))
    letters.read_files()
    row = _row(A + "15")
    with db.connect() as conn:
        held = {
            r["document_id"]: letters._due(letters.json.loads(r["facts"]), {})[0]
            for r in conn.execute("SELECT document_id, facts FROM letter_files")
        }
    assert row["read_from"] in ("d1", "d2") and row["due"] == held[row["read_from"]]
    for only in ("d1", "d2"):
        got = letters.overview(access.AccessScope("u2", frozenset({only})), TODAY)
        assert [r["read_from"] for r in got["rows"] if r["letter"] == A + "15"] == [only]


def test_who_may_not_open_a_letter_gets_nothing_of_it_from_the_assistant():
    """What the AI is given and what the panel opens with follow the person's own rights, on the real tables and with every file free to go to the AI."""
    from types import SimpleNamespace

    from app import assistant_opening, chat_analyst, chat_quick

    _paper("d1", f"{MINE}00015.pdf", _in())
    letters.read_files()
    letters.load_log(letter_log.read(_log((MINE + "00017", None, None, "SECRET MATTER", "Yes", None, None, None, None, "Open")))[0], "u1")
    reader = SimpleNamespace(_may_go=lambda ids: ids)

    def given(user, admin, allowed):
        return chat_analyst._letters(user, admin, frozenset(allowed), frozenset(), reader).text

    assert A + "00015" in given("u2", False, {"d1"}) and "00017" not in given("u2", False, {"d1"}) and "SECRET" not in given("u2", False, {"d1"})
    assert given("u3", False, set()) == ""
    nobody = access.AccessScope("u3", frozenset())
    assert assistant_opening._waiting(nobody, TODAY) == ([], []) and A not in str(chat_quick.beside("letters", nobody))


def test_open_letters_are_named_first_in_one_order_everywhere():
    def row(n, kind, late, due):
        return {"reference": n, "kind": kind, "days_late": late, "due": due}

    rows = [
        row("L-4", "access", 41, "2031-01-01"),
        row("L-3", "contract", 0, None),
        row("L-2", "contract", 0, "2031-03-01"),
        row("L-1", "contract", 9, "2031-02-01"),
        row("L-0", "contract", 9, "2031-02-01"),
    ]
    assert [r["reference"] for r in letters.first_order(rows)] == [
        "L-0",
        "L-1",
        "L-2",
        "L-3",
        "L-4",
    ]


def test_a_reply_held_only_as_the_file_of_a_question_is_said_to_be_held():
    _paper("d1", f"7_{MINE}00015.pdf", _in(by="14th December 2031"))
    _paper("d2", "8_XYZ-AB-PKG9-L-0014-31.pdf", _out())
    letters.read_files()
    scope = access.AccessScope("u1", frozenset({"d1"}), unrestricted=True, query_attachment_ids=frozenset({"d2"}))  # fmt: skip
    (reply,) = _row(A + "15", scope)["replies"]
    assert (reply["document_id"], reply["with_question"]) == (None, True)
    (reply,) = _row(A + "15")["replies"]
    assert (reply["document_id"], reply["with_question"]) == ("d2", False)


def test_an_attachment_with_the_replys_number_is_not_its_text():
    _paper("d1", f"7_{MINE}00015.pdf", _in(by="14th December 2031"))
    _paper("d2", "8_XYZ-AB-PKG9-L-0014-31 Attachment 1.pdf", "INVENTED DATA SHEET")
    letters.read_files()
    letters.link(A + "15", B + "14-31", True, "u1")
    scope = access.AccessScope("u1", frozenset({"d1"}), unrestricted=True, query_attachment_ids=frozenset({"d2"}))  # fmt: skip
    (reply,) = _row(A + "15", scope)["replies"]
    assert (reply["unread"], reply["with_question"]) == (True, False)


def test_a_newer_letter_on_the_matter_is_named_beside_a_reply_that_is_not_sent():
    """Live, 27 Dec 2026: a written reply can be older than the contractor's newest letter."""
    for n, day, more in (
        ("15", "November 04th, 2031", {}),
        ("16", "December 11th, 2031", {"subject": "REMINDER", "body": f"We remind COMPANY of our letter {MINE}00015."}),
        ("17", "December 12th, 2031", {}),  # the same subject
        ("18", "December 12th, 2031", {"subject": "SOMETHING ELSE"}),
        ("19", "December 1st, 2031", {}),  # before the reply was written
    ):  # fmt: skip
        _paper(f"d{n}", f"{MINE}000{n}.pdf", _in(f"000{n}", dated=day, **more))
    letters.read_files()
    line = (B + "0014-31", date(2031, 12, 9), MINE + "00015", "Reply", "No", None, "AB", None, None)
    letters.load_log(letter_log.read(_log((*line, "Under sign")))[0], "u1")
    assert {x["letter"] for x in api.LetterOut.model_validate(_row(A + "15")).model_dump()["newer"]} == {A + "16", A + "17"}
    assert _row(A + "16")["newer"] == []  # no reply is written for it
    letters.load_log(letter_log.read(_log((*line, "Closed")))[0], "u1")
    assert _row(A + "15")["newer"] == []  # sent: nothing to hold back


def test_a_doubtful_or_missing_date_of_the_reply_hides_no_newer_letter():
    _paper("d15", f"{MINE}00015.pdf", _in())
    _paper("d16", f"{MINE}00016.pdf", _in("00016", dated="December 11th, 2031"))
    _paper("d17", f"{MINE}00017.pdf", _in("00017", "REQUEST FOR PUMP DATA SHEETS OF ANOTHER AREA", dated="December 11th, 2031"))
    _paper("r14", f"{B}0014-31.pdf", _out(dated="December 9, 2032"))
    letters.read_files()
    letters.load_log(letter_log.read(_log((B + "0014-31", None, MINE + "00015", "Reply", "No", None, "AB", None, None, "Under sign")))[0], "u1")
    row = _row(A + "15")
    assert row["state"] == letters.WRITTEN and [x["letter"] for x in row["newer"]] == [A + "16"]
    _paper("d12", f"{MINE}00012.pdf", _in("00012", dated="October 1st, 2031"))
    _paper("d11", f"{MINE}00011.pdf", _in("00011", dated="December 12th, 2031"))  # a wrong date on an older letter
    _paper("d18", f"{MINE}00018.pdf", _in("00018", dated="December 12th, 2032"))
    letters.read_files()
    for wrong in (date(2032, 12, 9), date(2030, 12, 9)):  # a wrong year in the log neither hides the newer letter nor makes an older one newer
        letters.load_log(letter_log.read(_log((B + "0014-31", wrong, MINE + "00015", "Reply", "No", None, "AB", None, None, "Under sign")))[0], "u1")
        assert [x["letter"] for x in _row(A + "15")["newer"]] == [A + "16"]


def test_reading_a_letter_again_keeps_its_place_and_what_was_read(monkeypatch):
    _paper("z15", f"{MINE}00015.pdf", _in())
    letters.read_files()
    _paper("a15", f"{MINE}00015 copy.pdf", _in())
    with db.connect() as conn:
        conn.execute("UPDATE letter_files SET read_at='2020-12-01T00:00:00Z'")
    letters.read_files()
    front = _row(A + "15")["document_id"]
    monkeypatch.setattr(letters, "READER", letters.READER + 1)
    monkeypatch.setattr(letters, "now", lambda: "2031-12-19T00:00:00Z")
    assert letters.read_files() == 2 and _row(A + "15")["document_id"] == front == "a15"
    monkeypatch.setattr(letters, "READER", letters.READER + 1)
    monkeypatch.setattr(letters.letter_reader, "read", lambda *_a: 1 / 0)
    assert letters.read_files() == 2 and _row(A + "15")["subject"] == "REQUEST FOR PUMP DATA SHEETS" and letters.read_files() == 0


@pytest.mark.parametrize(("status", "waits"), [("Under sign", True), ("Signed and sent", False), ("Signed, not sent", True), ("Signed, to be sent", True), ("Signed", True), ("Sent", False), ("Signed and sent on 4 May 2031", False), ("Signed and sent by email", False), ("Signed and sent on hold", True), ("Sent for signature", True), ("Signed, will be sent", True), ("Signed, has not been sent", True), ("Signed but never sent", True)])
def test_a_reply_signed_and_sent_waits_for_nothing(status, waits):
    assert (letters._step(status) == letters.WRITTEN) == waits


@pytest.mark.parametrize(("status", "said"), [("Draft", False), ("On hold", False), ("Not sent", False), ("In review", False), ("Cancelled", False), ("Under sign", False), ("Signed and sent", True), ("Sent", True), ("Closed", True), ("", None), (None, None), ("Done?", None),
    ("Sent, awaiting response", True), ("Open - awaiting reply", True), ("Issued for review", True), ("Closed - approved", True), ("Sent. No reply yet", True), ("Closed - not required", True), ("Closed, hold lifted", True), ("Open - reply not yet received", True),
    ("Signed and sent by email, cancelled", False), ("Signed and sent by hand, not yet delivered", False), ("Will be sent", False), ("Ready to send", False), ("Issued for approval", True), ("Approved", False), ("Under review", False), ("Not yet issued", False), ("Hold", False), ("Not been sent", False), ("Has not been sent", False), ("Not yet been sent", False), ("Not been issued yet", False), ("Never sent", False), ("Never issued", False), ("Hasn't been sent yet", False), ("Cannot be sent yet", False), ("Not formally issued", False), ("Not yet officially sent", False), ("To be re-issued", False), ("To be re-sent", False), ("Haven’t sent", False), ("Re-issued", True), ("Sent. No reply yet", True)])
def test_one_rule_for_what_a_status_says(status, said):
    assert letters.sent_by(status) is said


@pytest.mark.parametrize(("status", "state"), [("Draft", letters.WRITTEN), ("Not sent", letters.WRITTEN), ("Done?", letters.CONFIRM), (None, letters.CONFIRM), ("Sent", letters.ANSWERED)])
def test_a_reply_that_the_log_does_not_show_as_sent_answers_nothing(status, state):
    _paper("d1", f"{MINE}00015.pdf", _in())
    letters.read_files()
    rows, _ = letter_log.read(_log((B + "0014-31", date(2031, 12, 9), MINE + "00015", "Reply", "No", None, "AB", None, None, status)))
    letters.load_log(rows, "u1")
    assert _row(A + "15")["state"] == state


@pytest.mark.parametrize("said", ["", "At the Earliest", "Within 7 days", "December 5th, 2031"])
def test_a_reply_date_that_is_empty_words_or_readable_is_not_called_unread(said):
    _paper("d1", f"{MINE}00015.pdf", _in(by=said))
    letters.read_files()
    assert _row(A + "15")["unread_dates"] == []


@pytest.mark.parametrize(("said", "date"), [("05/12/2031", True), ("5-Dec-31", True), ("6th of December 2", True), ("5 Dec 31", True), ("05/12", True), ("5 Dec", True), ("Page 1 of 1", False), ("Within 7 days", False), ("At the earliest, maybe", False), ("XYZ-AB-PKG9-LTR-0009-31", False), ("Clause 7.1.9 applies", False)])
def test_what_counts_as_a_written_date(said, date):
    assert bool(letter_reader.FIGURES.search(said)) is date


def test_a_date_that_cannot_be_read_is_shown_and_no_other_is_borrowed():
    _paper("d1", f"{MINE}00015.pdf", _in(dated="05/12/2031", by="05/01/2032", yours="XYZ-AB-PKG9-L-0009-31 dated 3 December 2030"))
    letters.read_files()
    row = _row(A + "15")
    assert row["dated"] is None and row["unread_dates"] == ["Date: 05/12/2031", "Reply date: 05/01/2032"]



def _office_log(*lines: tuple) -> bytes:
    """A log as an office keeps it: its own stage, the contractor's status, and the departments a matter went to (invented values)."""
    book = Workbook()
    ws = book.active
    ws.append(["SR", "Letter No.", "Date", "Subject", "Reply Required", "Due Date", "OUT", "IN", "Stage", "Status", "TR Status"])
    for n, line in enumerate(lines, 1):
        ws.append([n, *line])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_the_log_stage_the_contractors_status_and_the_departments_are_read_and_y_and_n_count():
    went, back = "To: AAA\nREF-1\n1 Dec 31", "REF-2\n4 Dec 31"
    rows, _ = letter_log.read(
        _office_log(
            (MINE + "00015", date(2031, 12, 1), "PUMPS", "Y", None, went, back, "3. In Evaluation - PMT", "Open", "Under sign"),
            (MINE + "00016", date(2031, 12, 1), "VALVES", "N", None, None, None, None, "Open", None),
            (MINE + "00017", date(2031, 12, 1), "PIPES", "maybe", None, None, None, None, "Open", None),
        )
    )
    assert [r.reply_wanted for r in rows] == [True, False, None]
    assert (rows[0].stage, rows[0].their_status) == ("3. In Evaluation - PMT", "Under sign")
    assert rows[0].sent_to == "To: AAA REF-1 1 Dec 31" and rows[0].came_back == "REF-2 4 Dec 31"
    letters.load_log(rows, "u1")
    line = _row(A + "15")
    assert (line["log_stage"], line["their_status"], line["sent_to"], line["came_back"]) == (
        "3. In Evaluation - PMT", "Under sign", "To: AAA REF-1 1 Dec 31", "REF-2 4 Dec 31")
    assert _row(A + "16")["state"] == letters.NOTHING_ASKED


@pytest.mark.parametrize(
    ("stage", "status", "state", "on_hold"),
    [
        ("Cancelled", "Open", letters.CLOSED, False),
        ("Duplicate Request", "Open", letters.CLOSED, False),
        (None, "Cancelled", letters.CLOSED, False),
        ("On Hold", "Open", letters.OPEN, True),
        (None, "Hold", letters.OPEN, True),
        (None, "On hold lifted, open", letters.OPEN, False),
        (None, "Hold released", letters.OPEN, False),
        (None, "Not on hold", letters.OPEN, False),
        (None, "Open - contractor asks cancellation", letters.OPEN, False),
        (None, "Open, not duplicate", letters.OPEN, False),
        (None, "Cancellation under review", letters.OPEN, False),
        ("2. In Evaluation - DOA", "Open", letters.OPEN, False),
    ],
)
def test_a_cancelled_line_is_closed_and_a_line_on_hold_is_never_late(stage, status, state, on_hold):
    rows, _ = letter_log.read(_office_log((MINE + "00015", date(2031, 1, 5), "PUMPS", "Yes", date(2031, 1, 15), None, None, stage, status, None)))
    letters.load_log(rows, "u1")
    line = _row(A + "15")
    assert (line["state"], line["on_hold"]) == (state, on_hold)
    assert bool(line["days_late"]) is (state == letters.OPEN and not on_hold)


@pytest.mark.parametrize(("stage", "state", "replies"), [("Cancelled", letters.OPEN, 0), ("On Hold", letters.WRITTEN, 1)])
def test_a_reply_line_that_is_cancelled_or_on_hold_answers_nothing(stage, state, replies):
    rows, _ = letter_log.read(
        _office_log(
            (MINE + "00015", date(2031, 12, 1), "PUMPS", "Yes", None, None, None, None, "Open", None),
        )
    )
    letters.load_log(rows, "u1")
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d2", B + "0014-31.pdf", _out())
    letters.read_files()
    letters.link(A + "15", B + "14-31", True, "u1")
    reply, _ = letter_log.read(_office_log((B + "0014-31", date(2031, 12, 9), "Reply", "No", None, None, None, stage, "Open", None)))
    letters.load_log(reply, "u1")
    line = _row(A + "15")
    assert (line["state"], len(line["replies"])) == (state, replies)


@pytest.mark.parametrize("first_is_dropped", [False, True])
def test_a_duplicate_line_never_closes_the_live_line_of_the_same_number(first_is_dropped):
    live = (MINE + "00015", date(2031, 12, 1), "PUMPS", "Yes", None, None, None, None, "Open", None)
    dropped = (MINE + "00015", date(2031, 12, 1), "PUMPS", "Yes", None, None, None, "Duplicate Request", "Open", None)
    rows, _ = letter_log.read(_office_log(*((dropped, live) if first_is_dropped else (live, dropped))))
    letters.load_log(rows, "u1")
    assert _row(A + "15")["state"] == letters.OPEN


@pytest.mark.parametrize("opening", ["Cancelled", "Canceled", "Duplicate", "Duplicated", "Letter cancelled", "8. Cancelled", "Request duplicate"])
@pytest.mark.parametrize("why", ["", " by client", " - superseded", " of ABC-1", ".", " (see remark)"])
def test_a_dropped_line_is_dropped_whatever_it_says_after(opening, why):
    assert letters._log_says({"status": "Open", "stage": opening + why}, letters._DROPPED)


@pytest.mark.parametrize("before", ["", "3. ", "Open - ", "Kept "])
@pytest.mark.parametrize("after", ["", " by client", " until data is released", " till the hold point is removed", " for approval"])
def test_on_hold_is_held_whatever_it_waits_for(before, after):
    assert letters._log_says({"status": before + "on hold" + after}, letters._HELD)


@pytest.mark.parametrize("said", ["Hold lifted", "On hold was lifted", "Hold, released", "On hold removed", "Not on hold", "No longer on hold", "Hold has been released, open", "On hold (lifted)", "On hold; released", "On hold. Released", "On hold / released", "Hold is now lifted", "Hold has now been lifted", "On hold since 3 Dec, released 10 Dec", "On hold status lifted", "Released from on hold", "Removed from on hold", "On hold - lifted", "On hold, now released", "Open", "Household items"])
def test_a_hold_that_is_lifted_or_negated_is_no_hold(said):
    assert not letters._log_says({"status": said}, letters._HELD)


def _stage_of(**change):
    letters.stage(A + "15", "u1", change)
    return _row(A + "15")


def test_a_letter_moves_from_received_to_issued_and_a_person_can_always_correct_it():
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d2", B + "0014-31.pdf", _out())
    letters.read_files()
    assert (_row(A + "15")["step"], _row(A + "15")["step_name"]) == (1, "Received")
    assert _stage_of(step=3)["step"] == 3
    assert (_stage_of(reply_needed=True, next_date="2031-12-20", note="  with the  team ")["next_date"], _row(A + "15")["note"]) == ("2031-12-20", "with the team")
    letters.link(A + "15", B + "14-31", True, "u1")  # the signed reply is loaded and linked: step 6 by itself, and not yet "answered"
    line = _row(A + "15")
    assert (line["step"], line["state"]) == (6, letters.WRITTEN)
    assert _stage_of(step=5)["step"] == 5  # a correction backwards stands
    issued = _stage_of(step=7)
    assert (issued["step"], issued["state"], issued["days_late"]) == (7, letters.ANSWERED, 0)
    with db.connect() as conn:
        said = [line["what"] for line in letter_stages.history(conn, A + "15")]
    assert said[0] == "step: Reply issued" and "reply needed: yes" in said and "step: In evaluation, project team" in said


def test_set_aside_and_no_reply_needed():
    _paper("d1", f"{MINE}00015.pdf", _in())
    letters.read_files()
    assert (_stage_of(aside="hold")["on_hold"], _row(A + "15")["days_late"]) == (True, 0)
    assert _stage_of(aside="cancelled")["state"] == letters.CLOSED
    assert _stage_of(aside=None, reply_needed=False)["state"] == letters.NOTHING_ASKED
    assert _stage_of(reply_needed=None)["state"] == letters.OPEN
    for bad in ({"step": 9}, {"aside": "gone"}, {"next_date": "soon"}, {"note": "x" * 301}):
        with pytest.raises(ValueError):
            letters.stage(A + "15", "u1", bad)
    with pytest.raises(LookupError):
        letters.stage(A + "99", "u1", {"step": 2})


def test_reply_needed_moves_to_preparing_and_a_linked_reply_is_step_six_without_any_step_set_by_hand():
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d2", B + "0014-31.pdf", _out())
    letters.read_files()
    assert _stage_of(reply_needed=True)["step"] == 4
    assert _stage_of(step=3)["step"] == 3  # a correction backwards stands
    letters.link(A + "15", B + "14-31", True, "u1")
    line = _row(A + "15")
    assert (line["step"], line["state"]) == (6, letters.WRITTEN)


def test_a_log_that_says_issued_later_outranks_an_earlier_mark():
    _paper("d1", f"{MINE}00015.pdf", _in())
    letters.read_files()
    _stage_of(step=2)
    rows, _ = letter_log.read(_office_log((MINE + "00015", date(2031, 12, 1), "PUMPS", "Yes", None, None, None, "7. Distributed", "Closed", None)))
    letters.load_log(rows, "u1")
    line = _row(A + "15")
    assert (line["step"], line["state"], line["days_late"]) == (7, letters.ANSWERED, 0)


def test_a_letter_with_no_file_can_be_marked_and_its_history_read(monkeypatch):
    monkeypatch.setattr(tq, "enabled", lambda: True)
    rows, _ = letter_log.read(_office_log((MINE + "00015", date(2031, 12, 1), "PUMPS", "Yes", None, None, None, None, "Open", None)))
    letters.load_log(rows, "u1")
    assert api.put_stage(A + "15", api.LetterStageIn(reply_needed=True), scope=ALL())["rows"][0]["step"] == 4
    assert api.get_history(A + "15", scope=ALL())["lines"][0]["what"] == "reply needed: yes"
    with pytest.raises(HTTPException) as none:
        api.put_stage(A + "99", api.LetterStageIn(step=2), scope=ALL())
    assert none.value.status_code == 404


def test_a_note_alone_does_not_reopen_a_letter_whose_reply_is_linked():
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d2", B + "0014-31.pdf", _out())
    letters.read_files()
    letters.link(A + "15", B + "14-31", True, "u1")
    before = _row(A + "15")["state"]
    assert _stage_of(note="filed")["state"] == before == letters.ANSWERED


def test_the_register_as_excel_loads_back_with_the_same_values(monkeypatch):
    monkeypatch.setattr(tq, "enabled", lambda: True)
    rows, _ = letter_log.read(
        _office_log(
            (MINE + "00015", date(2031, 12, 1), "PUMPS", "Y", date(2031, 12, 11), "To: AAA", "REF-2", "3. In Evaluation - PMT", "Open", "Under sign"),
            (MINE + "00016", date(2031, 12, 2), "VALVES", "N", None, None, None, None, "Info", None),
        )
    )
    letters.load_log(rows, "u1")
    letters.stage(A + "15", "u1", {"note": "=1+1"})
    got = api.get_register(scope=ALL())
    assert got.headers["content-disposition"].endswith('.xlsx"')
    again, left = letter_log.read(got.body)
    assert left == 0 and [r.reference for r in again] == [r.reference for r in rows]
    first = again[0]
    assert (first.subject, first.dated, first.due, first.reply_wanted, first.sent_to, first.came_back, first.their_status, first.status) == (
        "PUMPS", date(2031, 12, 1), date(2031, 12, 11), True, "To: AAA", "REF-2", "Under sign", "Open")
    assert first.stage == "3. In evaluation, project team"
    assert (again[1].status, again[1].reply_wanted) == ("Info", False)
    cells = [c for row in load_workbook(io.BytesIO(got.body))["Contractor IN"].iter_rows() for c in row]
    assert not [c for c in cells if c.data_type == "f"]


def test_the_register_keeps_a_hold_of_the_stage_cell_and_a_reply_only_the_log_names(monkeypatch):
    monkeypatch.setattr(tq, "enabled", lambda: True)
    book = Workbook()
    ws = book.active
    ws.append(["Letter No.", "Date", "Subject", "Reply Required", "Due Date", "Reply Reference No.", "Stage", "Status"])
    ws.append([MINE + "00015", date(2031, 1, 5), "PUMPS", "Yes", date(2031, 1, 15), None, "On Hold", "Open"])
    ws.append([MINE + "00016", date(2031, 1, 5), "VALVES", "Yes", date(2031, 1, 15), B + "0014-31", None, "Open"])
    out = io.BytesIO()
    book.save(out)
    rows, _ = letter_log.read(out.getvalue())
    letters.load_log(rows, "u1")
    was = [(_row(A + n)["state"], _row(A + n)["on_hold"], len(_row(A + n)["replies"])) for n in ("15", "16")]
    again, _ = letter_log.read(api.get_register(scope=ALL()).body)
    with db.connect() as conn:
        conn.execute("DELETE FROM letter_log")
    letters.load_log(again, "u1")
    assert [(_row(A + n)["state"], _row(A + n)["on_hold"], len(_row(A + n)["replies"])) for n in ("15", "16")] == was


def test_a_letter_of_the_same_series_is_never_linked_as_the_reply():
    _paper("d1", f"{MINE}00015.pdf", _in())
    _paper("d3", f"{MINE}00016.pdf", _in(number="00016"))
    letters.read_files()
    for other in (A + "16", A + "15"):
        with pytest.raises((ValueError, LookupError)):
            letters.link(A + "15", other, True, "u1")


def test_the_register_keeps_a_named_number_the_app_holds_nothing_of(monkeypatch):
    monkeypatch.setattr(tq, "enabled", lambda: True)
    rows, _ = letter_log.read(_log((MINE + "00015", date(2031, 1, 5), B + "0002-31 " + B + "0003-31", "PUMPS", "Yes", None, None, None, None, "Open")))
    letters.load_log(rows, "u1")
    again, _ = letter_log.read(api.get_register(scope=ALL()).body)
    assert again[0].answers == rows[0].answers and len(rows[0].answers) == 2

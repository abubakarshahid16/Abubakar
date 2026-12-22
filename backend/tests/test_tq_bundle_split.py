"""One e-mail file holding many query forms gives each form its own query (live read of 22 Dec 2026: 20 forms were kept as one query).
Invented numbers and text; no model, no network."""

from __future__ import annotations

import io

import pymupdf
import pytest

from app import db, upload
from app import technical_queries as tq
from app import technical_query_bundle as B
from app import technical_query_material as M
from app.config import settings

PRE = "ZZ-INV-ACME-"


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "b.sqlite")
    monkeypatch.setattr(settings, "technical_queries_enabled", True)
    monkeypatch.setattr(settings, "auth_mode", "disabled")
    db.reset_connection()
    db.init_db()
    tq.ensure_schema()
    with db.connect() as conn:
        conn.execute("INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES ('u1','one@example.test','One','-','x')")
    monkeypatch.setattr("app.technical_query_auto.refresh", lambda *a, **k: True)
    yield
    db.reset_connection()


def _page(number: str | None, body: str) -> str:
    return (f"Code: {PRE}{number}\nPage 1 of 1\n" if number else "") + body


def _pdf(pages: list[str]) -> bytes:
    pdf = pymupdf.open()
    for text in pages:
        pdf.new_page().insert_text((60, 60), text)
    data = pdf.tobytes()
    pdf.close()
    return data


def _mail(pages: list[str], number="CFC-00901", mid="m1") -> str:
    content = _pdf(pages)
    row, _job, _dup = upload.ingest(io.BytesIO(content), f"{mid}.pdf", split_merged=False)
    item, _ = tq.import_message(
        {"provider": "synthetic", "mailbox_id": "box", "provider_message_id": mid, "from_address": "sender@vendor.example", "to_addresses": [],
         "subject": f"{PRE}{number} - Invented pipes", "body": "See attached.",
         "attachments": [{"filename": f"{mid}.pdf", "media_type": "application/pdf", "size_bytes": len(content), "sha256": row["sha256"]}]},
        "u1", True, True)  # fmt: skip
    attachment = item["messages"][0]["attachments"][0]
    tq.link_attachment(item["id"], attachment["id"], row["id"], "u1", "u1", True, True)
    with db.connect() as conn:
        conn.execute("UPDATE query_attachments SET scan_status='static_check_passed' WHERE id=?", (attachment["id"],))
    return item["id"]


BUNDLE = [
    _page("CFC-00901", "Subject: Invented pipes\nPlease confirm the pipe material."),
    _page("CFC-00902", "Subject: Invented tank\nPlease confirm the tank lining."),
    _page("CFC-00902", "The tank sketch, continued. It follows our TQ-00907 of last week."),
    _page("CFC-00903", "Please confirm the slope."),
]


def _queries() -> dict[str, str]:
    with db.connect() as conn:
        return {r[0]: r[1] for r in conn.execute("SELECT ref_key, id FROM technical_queries")}


def _words(document_id: str) -> str:
    from app import stored_paths

    with db.connect() as conn:
        path = conn.execute("SELECT stored_path FROM documents WHERE id=?", (document_id,)).fetchone()[0]
    return "\n".join(B._texts(str(stored_paths.local(path))))


@pytest.mark.parametrize("text, number", [
    (f"Code: {PRE}CFC-00902", "CFC-00902"),
    (f"CFC No.\n{PRE}CFC-00902\nDate", "CFC-00902"),
    (f"Document No: {PRE}TQ-00902 Rev. 0", "TQ-00902"),
    (f"Technical Query No.: {PRE}TQ-00902-R1 | Rev 1", "TQ-00902"),
    (f"Previous correspondence\nCFC No: {PRE}CFC-00902", None),
    ("line\n" * 30 + f"CFC No: {PRE}CFC-00902", None),
    (f"Reference: {PRE}CFC-00902", None),
    (f"Our code {PRE}CFC-00902 was answered last week.", None),
    (f"Code: {PRE}CFC-00902 was answered last week", None),
    ("Code: CFC-902", None),
])  # fmt: skip
def test_a_form_is_known_by_its_own_number_line_only(text, number):
    assert [n for _key, n in B.own_numbers(text)] == ([PRE + number] if number else [])


def test_each_form_gets_its_own_query_with_its_own_pages_and_the_mails_query_reads_only_its_own():
    first = _mail(BUNDLE)
    assert B.split_query(first) == 2
    queries = _queries()
    assert set(queries) == {f"{PRE}CFC-901", f"{PRE}CFC-902", f"{PRE}CFC-903"}
    tank = tq.get(queries[f"{PRE}CFC-902"], "u1", True, True)
    assert tank["owner_user_id"] == "u1" and tank["title_short"] == "Invented tank" and tank["ref_type"] == "CFC"
    assert "pages 2 to 3 of the file m1.pdf" in tank["messages"][0]["body"] and tank["messages"][0]["from_address"] == "sender@vendor.example"
    (paper,) = tank["messages"][0]["attachments"]
    assert "tank lining" in _words(paper["document_id"]) and "sketch" in _words(paper["document_id"]) and "slope" not in _words(paper["document_id"])
    whole, own = tq.get(first, "u1", True, True)["messages"][0]["attachments"]
    assert whole["parse_status"] == "split" and whole["document_id"] is None
    assert "pipe material" in _words(own["document_id"]) and "tank" not in _words(own["document_id"])
    with db.connect() as conn:
        assert M.own_attachment_ids(conn, first, None) == {own["document_id"]}
        held = conn.execute("SELECT document_id FROM query_attachments WHERE id=?", (whole["id"],)).fetchone()[0]
        assert held and {held, own["document_id"], paper["document_id"]} <= tq.unfiled_attachment_ids(conn)  # none enters library search
        assert conn.execute("SELECT raw_storage_ref FROM query_messages WHERE query_id=?", (tank["id"],)).fetchone()[0] is None
        assert "opened=2" in conn.execute("SELECT detail FROM query_events WHERE event='file_split'").fetchone()[0]
    assert B.split_query(first) == 0 and B.split_stored() == 0 and set(_queries()) == set(queries)  # a repeat changes nothing


def test_a_number_whose_query_reads_the_form_already_is_left_alone_and_a_stopped_split_goes_on():
    other = _mail(BUNDLE[1:3], number="CFC-00902", mid="m0")
    B.split_stored()
    before = tq.get(other, "u1", True, True)
    first = _mail(BUNDLE)
    assert B.split_stored() == 1
    after = tq.get(other, "u1", True, True)
    assert after["status"] == before["status"] and len(after["messages"]) == 1
    with db.connect() as conn:  # stopped before the end: the check runs again and finds everything made
        conn.execute("UPDATE query_attachments SET bundle_checked_at=NULL")
    B.split_stored()
    assert len(_queries()) == 3 and first in _queries().values()


def test_two_forms_or_a_person_s_decision_leave_the_mails_query_as_it_is():
    two = _mail(BUNDLE[:2], mid="m2")
    assert B.split_query(two) == 0 and len(tq.get(two, "u1", True, True)["messages"][0]["attachments"]) == 1
    with db.connect() as conn:
        assert conn.execute("SELECT 1 FROM query_events WHERE event='file_not_split'").fetchone()
        conn.execute("UPDATE technical_queries SET status='approved', ref_key=? WHERE id=?", (f"{PRE}CFC-990", two))
    done = _mail(BUNDLE, mid="m3")
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET status='approved' WHERE id=?", (done,))
    assert B.split_query(done) == 2
    item = tq.get(done, "u1", True, True)
    assert item["status"] == "approved" and [a["parse_status"] == "split" for a in item["messages"][0]["attachments"]] == [False]


UNCLEAR = {
    "a covering letter": [_page(None, "Please ALSO confirm the design pressure."), *BUNDLE],
    "a scanned page": [*BUNDLE, ""],
    "two numbers on one page": [*BUNDLE, _page("CFC-00904", f"Code: {PRE}CFC-00905\nBoth on one page.")],
    "a second form lower down": [*BUNDLE, _page("CFC-00904", f"Reference: none\nCode: {PRE}CFC-00905\nBoth on one page.")],
    "a number misread beside another": [*BUNDLE, f"Code: {PRE}CFC-OO904\nCFC No: {PRE}CFC-00901\nPlease confirm."],
    "a sheet naming only its parent": [*BUNDLE, f"Continuation sheet\nRefer to\nCFC No: {PRE}CFC-00901\nOne more question."],
    "a number not read": [*BUNDLE, f"Code: {PRE}CFC-00906/B\nPlease confirm."],
}


@pytest.mark.parametrize("pages", UNCLEAR.values(), ids=UNCLEAR.keys())
def test_a_file_that_is_not_clear_stays_whole_and_the_history_says_which_page(pages):
    first = _mail(pages)
    assert B.split_query(first) == 0 and len(_queries()) == 1
    (whole,) = tq.get(first, "u1", True, True)["messages"][0]["attachments"]
    assert whole["document_id"] and not whole["split_at"]
    with db.connect() as conn:
        said = conn.execute("SELECT detail FROM query_events WHERE event='file_not_split'").fetchone()[0]
    assert "pages with no single number of their own: page" in said


def _state(query_id: str, status: str | None = None) -> str:
    with db.connect() as conn:
        if status:
            conn.execute("UPDATE technical_queries SET status=? WHERE id=?", (status, query_id))
        return conn.execute("SELECT status FROM technical_queries WHERE id=?", (query_id,)).fetchone()[0]


def _reads(query_id: str) -> str:
    with db.connect() as conn:
        return "\n".join(_words(d) for d in sorted(M.own_attachment_ids(conn, query_id, None)))


def test_a_changed_form_joins_its_query_or_the_whole_file_stays_readable():
    other = _mail([_page("CFC-00902", "An older question.")], number="CFC-00902", mid="m0")
    B.split_stored()
    first = _mail(BUNDLE)
    assert B.split_stored() == 2 and "tank lining" in _reads(other) and "tank" not in _reads(first)  # nobody worked on it: it joins
    worked = _mail([_page("CFC-00912", "An older question.")], number="CFC-00912", mid="m5")
    B.split_stored()
    _state(worked, "approved")
    again = _mail([_page(f"CFC-0091{n}", f"Question {n}: confirm.") for n in (1, 2, 3)], number="CFC-00911", mid="m6")
    assert B.split_stored() == 1 and _state(worked) == "approved" and "Question 2" not in _reads(worked)
    assert "Question 2" in _reads(again)  # nothing asked is read by nobody
    with db.connect() as conn:
        said = [r[0] for r in conn.execute("SELECT detail FROM query_events WHERE query_id=? AND event='file_split'", (again,))]
    assert "Question 3" not in _reads(again) and f"kept here: {PRE}CFC-00912" in said[0]


def test_a_form_is_read_already_only_when_another_copy_prints_all_its_words_in_order():
    old = "CFC form\nPage 1 of 3\nThe drawing shows 8 mm.\nConfirm the lining.\nDate: 1"
    assert B._prints(old, old.replace("Page 1 of 3", "Page 7 of 41"))
    assert not B._prints(old + "\nCompany evaluation: agreed", old)
    line = "[ ] 3. Conflict between two of the held documents\n"
    body = "Subject: the invented pipe rack and its lining\nThe held specification and the drawing do not say the same.\n"
    foot = "Invented form foot\nInvented form head\n"
    body = "Invented form head\n" + body + "[ ] 2. Missing or unclear information\n"
    old += "\nInvented form foot"
    lists = "Contractor shall supply:\n1. the actuator of the inlet valve with its cables\nCompany shall supply:\n2. the lining\n"
    moved = "Contractor shall supply:\nCompany shall supply:\n1. the actuator of the inlet valve with its cables\n2. the lining\n"
    assert not B._prints(body + lists + old, body + moved + old)  # moved from one list to another: another question
    assert B._prints(body + foot + line + old, body + line + foot + old)  # a tick-box line after the page break
    assert not B._prints(old + "\nThe wall shall be 9 mm thick", "The wall shall be 9 mm thick\n" + old)  # a figure's place matters
    assert not B._prints("The valve is not required to be tested.\n" + old, "The valve is required to be tested.\n" + old)
    assert not B._prints("Test for 30 minutes at the shop.\n" + old, "Test at the shop.\n" + old)
    assert B._prints(old + "\nEnvelope ID: 0A1B2C3D-0000-1111-2222-0123456789AB", old + "\nEnvelope ID: 9A1B2C3D-0000-1111-2222-0123456789AF")
    signed = old + "\nPrepared by Reviewed by Approved by\nLead Engineer Project Manager\nA. One B. Two"
    more = signed.replace("the lining.\nDate", "the\nlining. Date").replace("Lead Engineer", "Lead Engineer Quality Manager").replace("A. One", "A. One C. Three")
    top = "Prepared\nChecked\nApproved\nA. One\nB. Two\nC. Three\nPlease confirm that the PTFE seat is acceptable.\nCost Impact: High\n"
    assert not B._prints(top + old, top.replace(" PTFE", "") + old) and not B._prints(top + old, top.replace(" High", "") + old)
    assert B._prints(more, signed)  # sent again with one more approver, its lines broken elsewhere
    for ask, was in [("The valve is required to be tested.", "The valve is not required to be tested."), ("Test at the shop.", "Test for 30 minutes at the shop."),
                     ("Work will start.", "Work will not start."), ("List:", "List:\n2 XV-102 6 600 A105")]:  # fmt: skip
        for near in ("The datasheet was reviewed and approved by COMPANY.\n", "Prepared: A. One Checked: B. Two Approved: C. Three\n", signed + "\n"):
            assert not B._prints(near + was + "\n" + old, near + ask + "\n" + old), (near, was)
    assert not B._prints("Thickness of the wall is\n8\nReply\n16", "Thickness of the wall is\n16")  # a changed last value, found later
    assert not B._prints(old + "\n16 mm\nshows 16", old.replace("8 mm", "16 mm"))
    assert not B._prints(old, old + "\nSheet 4 also shows no drain: is one needed?")
    other = _mail([_page("CFC-00902", old), "Data sheet\nThe drawing shows 16 mm."], number="CFC-00902", mid="m0")
    B.split_stored()
    _state(other, "approved")
    first = _mail([BUNDLE[0], _page("CFC-00902", old.replace("8 mm", "16 mm")), BUNDLE[3]])
    B.split_stored()
    assert "shows 16 mm" in _reads(first)


def test_a_person_who_takes_a_query_up_while_it_is_joined_keeps_it(monkeypatch):
    other = _mail([_page("CFC-00902", "An older question.")], number="CFC-00902", mid="m0")
    B.split_stored()
    first, real = _mail(BUNDLE), B._stored
    monkeypatch.setattr(B, "_stored", lambda part: (_state(other, "approved") if "902" in part["filename"] else None, real(part))[1])
    for _again in range(2):
        B.split_stored()
        assert _state(other) == "approved" and "tank" not in _reads(other) and "tank lining" in _reads(first)
        with db.connect() as conn:
            conn.execute("UPDATE query_attachments SET bundle_checked_at=NULL")


def test_a_joined_query_is_asked_and_changed_in_one_step(monkeypatch):
    other = _mail([_page("CFC-00902", "An older question.")], number="CFC-00902", mid="m0")
    real, open_now = tq._insert_attachments, []
    monkeypatch.setattr(tq, "_insert_attachments", lambda conn, *a: (open_now.append(conn.in_transaction), real(conn, *a))[1])
    begun = []
    db.connect().set_trace_callback(lambda sql: begun.append(sql.split()[0]) if sql.split()[0] in ("BEGIN", "COMMIT") else None)
    tq.import_message({"provider": "synthetic", "mailbox_id": "box", "provider_message_id": "x9", "from_address": "a@vendor.example",
                       "subject": f"{PRE}CFC-00902", "body": "-", "attachments": []}, "u1", True, True, join_if=B._UNTOUCHED)  # fmt: skip
    db.connect().set_trace_callback(None)
    assert open_now == [True] and begun[-2:] == ["BEGIN", "COMMIT"] and len(tq.get(other, "u1", True, True)["messages"]) == 2


def test_a_form_that_could_not_be_made_keeps_the_whole_file(monkeypatch):
    first, real = _mail(BUNDLE), B._part
    monkeypatch.setattr(B, "_part", lambda row, form: None if form["number"].endswith("902") else real(row, form))
    assert B.split_stored() == 1 and "tank lining" in _reads(first)


@pytest.mark.parametrize("status", ["approved", "resolved", "sent"])
def test_a_library_query_a_person_finished_is_never_reopened(status):
    item, _ = tq.import_message(
        {"provider": "library", "mailbox_id": "", "provider_message_id": "lib1", "from_address": "library", "to_addresses": [],
         "subject": f"{PRE}CFC-00902 - Invented tank", "body": "-", "attachments": []}, None, True, True)  # fmt: skip
    _state(item["id"], status)
    first = _mail(BUNDLE)
    assert B.split_stored() == 1 and _state(item["id"]) == status and "tank lining" in _reads(first)


@pytest.mark.parametrize("owner", ["u1", None])
def test_a_reply_for_the_whole_file_cannot_be_approved_after_a_stop(monkeypatch, owner):
    first, asked = _mail(BUNDLE), []
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET owner_user_id=? WHERE id=?", (owner, first))
    _state(first, "awaiting_review")

    def refresh(query_id, *a, **k):
        asked.append(query_id)
        if asked.count(first) == 1:
            raise RuntimeError("stopped")
        return True

    monkeypatch.setattr("app.technical_query_auto.refresh", refresh)
    monkeypatch.setattr("app.technical_query_jobs.prepare_unowned", refresh)
    B.split_stored()
    assert _state(first) == "drafting"
    B.split_stored()
    assert asked.count(first) == 2 and "tank" not in _reads(first)
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM query_events WHERE event='file_split' AND query_id=?", (first,)).fetchone()[0] == 1


def test_the_same_file_sent_again_is_not_read_whole_again():
    first = _mail(BUNDLE)
    B.split_stored()
    assert _mail(BUNDLE + [_page("CFC-00903", "A note.")], mid="m7") == first
    with db.connect() as conn:
        whole, late = [r[0] for r in conn.execute("SELECT id FROM query_attachments WHERE split_from IS NULL ORDER BY created_at")]
        conn.execute("UPDATE query_attachments SET document_id=(SELECT document_id FROM query_attachments WHERE id=?) WHERE id=?", (whole, late))
    B.split_stored()
    assert "tank" not in _reads(first)


def test_a_blocked_file_is_never_split(monkeypatch):
    from app import claude_approved

    monkeypatch.setattr(claude_approved, "_blocked_ids", lambda hashes: frozenset(hashes))
    assert B.split_query(_mail(BUNDLE)) == 0 and len(_queries()) == 1


def test_a_stop_half_way_is_taken_up_and_no_part_is_left_loose(monkeypatch):
    first = _mail(BUNDLE)
    real, left = B._attach, [1]

    def broken(*a, **k):
        if left and left.pop():
            raise RuntimeError("stopped")
        return real(*a, **k)

    monkeypatch.setattr(B, "_attach", broken)
    assert B.split_stored() == 0
    assert B.split_stored() == 2 and len(_queries()) == 3
    with db.connect() as conn:
        loose = conn.execute("SELECT COUNT(*) FROM documents WHERE id NOT IN (SELECT document_id FROM query_attachments WHERE document_id IS NOT NULL)")
        assert loose.fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM query_attachments WHERE document_id IS NULL").fetchone()[0] == 0
    assert [a["parse_status"] for a in tq.get(first, "u1", True, True)["messages"][0]["attachments"]].count("split") == 1


def test_an_approval_given_during_the_split_stands(monkeypatch):
    first = _mail(BUNDLE)
    real = B._stored

    def stored(part):
        with db.connect() as conn:
            conn.execute("UPDATE technical_queries SET status='approved' WHERE id=?", (first,))
        return real(part)

    monkeypatch.setattr(B, "_stored", stored)
    B.split_stored()
    item = tq.get(first, "u1", True, True)
    assert item["status"] == "approved" and [a["document_id"] is not None for a in item["messages"][0]["attachments"]].count(True) == 1
    assert item["messages"][0]["attachments"][0]["split_at"] is None


def test_the_access_checks_still_count_the_whole_file():
    from app.api import technical_queries as api

    first = _mail(BUNDLE)
    with db.connect() as conn:
        whole = conn.execute("SELECT document_id FROM query_attachments").fetchone()[0]
    B.split_query(first)
    assert whole in api._attachment_documents(tq.get(first, "u1", True, True))


def test_two_threads_split_once():
    import threading

    first = _mail(BUNDLE)
    threads = [threading.Thread(target=B.split_query, args=(first,)) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(_queries()) == 3 and len(tq.get(first, "u1", True, True)["messages"][0]["attachments"]) == 2


def test_off_is_off(monkeypatch):
    monkeypatch.setattr(settings, "technical_query_bundle_split_enabled", False)
    assert B.split_query(_mail(BUNDLE)) == 0 and len(_queries()) == 1


def test_the_forms_are_readable_by_exactly_the_files_readers():
    first = _mail(BUNDLE)
    with db.connect() as conn:
        bundle = conn.execute("SELECT document_id FROM query_attachments").fetchone()[0]
        conn.execute("INSERT INTO roles(id,name,description,created_at) VALUES ('r1','Invented readers','-','x')")
        conn.execute("INSERT INTO document_role_access(document_id,role_id,permission,granted_at) VALUES (?,'r1','read','x')", (bundle,))
    B.split_query(first)
    with db.connect() as conn:
        for (doc,) in conn.execute("SELECT id FROM documents WHERE id<>?", (bundle,)).fetchall():
            assert [r[0] for r in conn.execute("SELECT role_id FROM document_role_access WHERE document_id=?", (doc,))] == ["r1"]
        conn.execute("DELETE FROM document_role_access WHERE document_id=?", (bundle,))
        assert conn.execute("SELECT COUNT(*) FROM document_role_access").fetchone()[0] == 0  # taken away from the file: from its forms too


def test_forms_of_two_kinds_stay_together():
    first = _mail([_page("TQ-00901", "Please confirm."), *BUNDLE[1:]], number="TQ-00901")
    assert B.split_query(first) == 0 and len(_queries()) == 1

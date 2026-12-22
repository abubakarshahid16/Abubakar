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


def test_a_number_with_a_query_already_is_left_alone_and_a_stopped_split_goes_on():
    other = _mail([_page("CFC-00902", "Its own mail.")], number="CFC-00902", mid="m0")
    B.split_stored()
    before = tq.get(other, "u1", True, True)
    first = _mail(BUNDLE)
    assert B.split_stored() == 1
    after = tq.get(other, "u1", True, True)
    assert after["status"] == before["status"] and len(after["messages"]) == 1
    with db.connect() as conn:  # stopped before the end: the check runs again and finds everything made
        conn.execute("UPDATE query_attachments SET bundle_checked_at=NULL")
    assert B.split_stored() == 0 and len(_queries()) == 3 and first in _queries().values()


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
        assert conn.execute("SELECT COUNT(*) FROM query_attachments WHERE document_id IS NULL OR split_from IS NOT NULL").fetchone()[0] == 1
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

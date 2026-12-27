"""The forms inside a .zip an e-mail brought are read like files attached directly (23 Dec 2026: twenty queries came in as zips and none was
read). Invented numbers and text; no model, no network."""

from __future__ import annotations

import hashlib
import io
import zipfile
from email.message import EmailMessage
from types import SimpleNamespace

import pytest

from app import attachment_safety, db, gmail_worker, technical_query_jobs
from app import technical_queries as tq
from app import technical_query_material as M
from app import technical_query_zip as Z
from tests.test_tq_bundle_split import PRE, _pdf, _queries, store  # noqa: F401 - `store` is the fixture
from tests.test_tq_files_split import _form, _held, _word


def _zip(files: dict[str, bytes], method=zipfile.ZIP_DEFLATED) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", method) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


ONE = {"form.docx": _word("CFC-00901", "Please confirm the pipe."), "form.pdf": _form("CFC-00901", "Please confirm the pipe.")}


class _Client:
    def __init__(self, files: dict[str, bytes], subject: str):
        self.files, self.fetched = files, 0
        mail = EmailMessage()
        mail["Subject"] = subject
        mail.set_content("Please see attached.")
        for name, data in files.items():
            mail.add_attachment(data, maintype="application", subtype="zip", filename=name)
        self.raw = mail.as_bytes()
        self.message = SimpleNamespace(
            provider_message_id="g1", thread_id="t1", from_address="sender@vendor.example", to_addresses=[], cc_addresses=[], subject=subject,
            body="Please see attached.", received_at="2026-12-23T08:00:00Z", label_ids=["L1"],
            attachments=[{"filename": n, "media_type": "application/zip", "size_bytes": len(d), "attachment_id": n} for n, d in files.items()])  # fmt: skip

    def raw_message(self, _id):
        return self.raw

    def attachment(self, _id, name):
        self.fetched += 1
        return self.files[name]


def _bring(client) -> dict:
    return gmail_worker._process_message(
        client, "g1", mailbox_id="box", actor_user_id="u1", admin_role=None, label_id="L1", mailbox_address="me@example.test", message=client.message
    )


def _rows() -> dict[str, dict]:
    with db.connect() as conn:
        return {r["filename"]: dict(r) for r in conn.execute("SELECT * FROM query_attachments ORDER BY rowid")}


@pytest.fixture
def prepared(monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr(technical_query_jobs, "enqueue", lambda query_id, *a, **k: asked.append(query_id))
    return asked


def test_the_forms_in_a_new_mails_zip_are_the_querys_own_and_reading_it_again_changes_nothing(prepared):
    client = _Client({"papers.zip": _zip({"in/form.docx": ONE["form.docx"], "in/form.pdf": ONE["form.pdf"], "in/list.xlsx": b"x", "__MACOSX/._form.pdf": b"x"})}, f"{PRE}CFC-00901 Pipe")
    done = _bring(client)
    rows = _rows()
    assert list(rows) == ["papers.zip", "form.docx", "form.pdf", "list.xlsx"] and rows["papers.zip"]["scan_status"] == Z.OPENED
    assert _held(done["query_id"]) == {"form.docx", "form.pdf"} and rows["form.pdf"]["scan_status"] == attachment_safety.CLEAN
    assert rows["list.xlsx"]["document_id"] is None and prepared == [done["query_id"]]
    assert _bring(client)["duplicate"] and _rows() == rows and client.fetched == 1


def test_a_zip_with_several_forms_gives_each_its_own_query(prepared):
    two = {**{f"a{k[4:]}": v for k, v in ONE.items()}, "b.pdf": _form("CFC-00902", "Please confirm the tank.")}
    _bring(_Client({"papers.zip": _zip(two)}, "Two forms"))
    q = _queries()
    assert _held(q[f"{PRE}CFC-901"]) == {"a.docx", "a.pdf"} and _held(q[f"{PRE}CFC-902"]) == {"b.pdf"}
    with db.connect() as conn:  # the zip itself is not named as a file nobody read
        assert not conn.execute("SELECT 1 FROM query_messages WHERE body LIKE '%papers.zip%'").fetchone()


def test_a_stop_half_way_is_taken_up_and_no_file_comes_twice(prepared, monkeypatch):
    client = _Client({"papers.zip": _zip(ONE)}, f"{PRE}CFC-00901 Pipe")
    real, seen = gmail_worker.take_in, []

    def stops(query_id, attachment_id, filename, *a):
        seen.append(filename)
        if filename == "form.pdf" and seen.count(filename) == 1:
            raise OSError("stopped")
        return real(query_id, attachment_id, filename, *a)

    monkeypatch.setattr(gmail_worker, "take_in", stops)
    with pytest.raises(OSError):
        _bring(client)
    assert _rows()["papers.zip"]["scan_status"] == "pending"
    done = _bring(client)
    assert _held(done["query_id"]) == {"form.docx", "form.pdf"} and len(_rows()) == 3 and seen == ["form.docx", "form.pdf", "form.pdf"]


def _old(client) -> str:
    """A mail stored before the app could open a zip: its query stands there with the zip unread."""
    digest, path = gmail_worker._store_raw_email(client.raw)
    m = client.message
    item, _ = tq.import_message(
        {"provider": "gmail", "mailbox_id": "box", "provider_message_id": "g1", "from_address": m.from_address, "subject": m.subject, "body": m.body,
         "raw_message_hash": digest, "raw_storage_ref": path, "attachments": m.attachments}, "u1", False, True)  # fmt: skip
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET files_checked_at='x'")
    return item["id"]


@pytest.fixture
def again(monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr("app.technical_query_auto.refresh", lambda query_id, *a, **k: asked.append(query_id) or True)
    return asked


def test_a_stored_mails_zip_is_opened_once_from_the_kept_original_and_its_query_is_prepared_again(again):
    query = _old(_Client({"papers.zip": _zip(ONE)}, f"{PRE}CFC-00901 Pipe"))
    assert Z.open_stored() == 1 and _held(query) == {"form.docx", "form.pdf"} and again == [query]
    assert Z.open_stored() == 0 and again == [query]


def test_a_stored_mails_zip_is_opened_after_the_data_moved_to_another_mac(again):
    query = _old(_Client({"papers.zip": _zip(ONE)}, f"{PRE}CFC-00901 Pipe"))
    with db.connect() as conn:
        conn.execute("UPDATE query_messages SET raw_storage_ref='/Users/old/data/technical_query_mail/' || raw_message_hash || '.eml'")
    assert Z.open_stored() == 1 and _held(query) == {"form.docx", "form.pdf"} and again == [query]


def test_a_stored_zip_stopped_before_its_query_was_prepared_is_taken_up_at_the_next_start(again, monkeypatch):
    query = _old(_Client({"papers.zip": _zip(ONE)}, f"{PRE}CFC-00901 Pipe"))
    with monkeypatch.context() as m:
        m.setattr("app.technical_query_files.split_query", lambda _q: 1 / 0)
        assert Z.open_stored() == 0 and again == []
    assert Z.open_stored() == 1 and again == [query] and len(_rows()) == 3


def test_a_preparation_already_waiting_sees_the_files_that_came_in_since():
    query = _old(_Client({"papers.zip": _zip(ONE)}, f"{PRE}CFC-00901 Pipe"))
    job = technical_query_jobs.enqueue(query, {"d1"}, "u1", True, False, start_thread=False)
    assert technical_query_jobs.enqueue(query, {"d1", "d2"}, "u1", True, False, start_thread=False) == job
    technical_query_jobs.enqueue(query, {"d1", "d2", "d3"}, "u2", True, False, start_thread=False)  # another person's scope is never lent
    with db.connect() as conn:
        assert '["d1", "d2"]' in conn.execute(f"SELECT caller_json FROM {technical_query_jobs.TABLE} WHERE id=?", (job,)).fetchone()[0]


def test_a_query_a_person_has_worked_on_keeps_its_reply_and_a_changed_original_is_not_used(again):
    query = _old(_Client({"papers.zip": _zip(ONE)}, f"{PRE}CFC-00901 Pipe"))
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET confirmed_question='Which pipe?'")
    assert Z.open_stored() == 0 and _held(query) == set() and _rows()["papers.zip"]["scan_status"] == "pending"
    with db.connect() as conn:
        conn.execute("UPDATE technical_queries SET confirmed_question=NULL")
        conn.execute("UPDATE query_messages SET raw_message_hash='other'")
    assert Z.open_stored() == 0 and _rows()["papers.zip"]["scan_status"] == Z.NOT_OPENED and again == []


def test_the_writer_is_not_told_that_an_opened_zip_was_not_read(prepared):
    done = _bring(_Client({"papers.zip": _zip(ONE)}, f"{PRE}CFC-00901 Pipe"))
    with db.connect() as conn:
        ids = {r[0] for r in conn.execute("SELECT document_id FROM query_attachments WHERE document_id IS NOT NULL")}
        said, carried = M.material(conn, done["query_id"], frozenset(ids))
        assert carried == ids and "(1 attachment" not in said
        conn.execute("UPDATE query_attachments SET scan_status=? WHERE filename='papers.zip'", (Z.NOT_OPENED,))
        assert "(1 attachment" in M.material(conn, done["query_id"], frozenset(ids))[0]


def test_a_file_that_is_no_real_form_is_named_and_the_others_are_read(prepared):
    done = _bring(_Client({"papers.zip": _zip({"bad.pdf": b"not a pdf", "empty.pdf": b"", **ONE, "more.zip": _zip(ONE)})}, f"{PRE}CFC-00901 Pipe"))
    rows = _rows()
    assert _held(done["query_id"]) == {"form.docx", "form.pdf"} and rows["papers.zip"]["scan_status"] == Z.OPENED
    assert rows["bad.pdf"]["scan_status"] == rows["empty.pdf"]["scan_status"] == attachment_safety.UNREADABLE
    assert rows["more.zip"]["scan_status"] == Z.NOT_OPENED and rows["more.zip"]["document_id"] is None and len(rows) == 6  # listed, never opened


def test_a_zip_in_the_zip_does_not_keep_the_other_forms_from_their_own_queries(prepared):
    _bring(_Client({"papers.zip": _zip({**ONE, "b.pdf": _form("CFC-00902", "Please confirm the tank."), "more.zip": _zip(ONE)})}, "Two forms"))
    assert {f"{PRE}CFC-901", f"{PRE}CFC-902"} <= set(_queries())


def _locked() -> bytes:
    data = bytearray(_zip({"a.pdf": b"x"}))
    data[data.index(b"PK\x01\x02") + 8] |= 1
    return bytes(data)


@pytest.mark.parametrize(
    ("content", "why"),
    [(b"no zip at all", "damaged"), (_zip({}), "empty"), (_locked(), "password"), (_zip({f"{i}.txt": b"" for i in range(Z.MAX_FILES + 1)}), "too many")],
    ids=["damaged", "empty", "password", "too many"],  # never the zip's own bytes: they hold the time of the run
)  # fmt: skip
def test_a_zip_that_cannot_be_opened_says_why_and_the_mail_is_still_taken_in(prepared, content, why):
    done = _bring(_Client({"papers.zip": content}, f"{PRE}CFC-00901 Pipe"))
    row = _rows()["papers.zip"]
    assert done["query_id"] and row["scan_status"] == Z.NOT_OPENED and why in row["scan_detail"]


def test_the_limit_counts_what_really_comes_out(monkeypatch):
    monkeypatch.setattr(Z, "MAX_TOTAL_BYTES", 1_000_000)
    with pytest.raises(Z.Refused, match="too large"):
        Z.files_in(_zip({"a.pdf": b"0" * 600_000, "b.pdf": b"0" * 600_000}))
    monkeypatch.setattr(Z, "MAX_ENTRIES", 1)
    with pytest.raises(Z.Refused, match="too many"):
        Z.files_in(_zip(ONE))


def test_a_name_inside_is_never_a_path():
    names = [n for n, _ in Z.files_in(_zip({"../../etc/a.pdf": b"x", "C:\\in\\b.pdf": b"x", "c\n\x07d.pdf": b"x", "e" * 300 + ".pdf": b"x"}))]
    assert names[:3] == ["a.pdf", "b.pdf", "c d.pdf"] and len(names[3]) <= 200 and names[3].endswith(".pdf")
    assert hashlib.sha256(Z.files_in(_zip({"a.pdf": b"x"}))[0][1]).hexdigest() == hashlib.sha256(b"x").hexdigest()


def test_a_piece_one_token_too_long_is_cut_again_and_keeps_its_place(monkeypatch):
    from app import chunker, docx_chunks
    from app.config import settings

    monkeypatch.setattr(chunker, "count_tokens", lambda text: len(text.split()))
    top = settings.chunk_max_tokens
    long = chunker.Block("prose", " ".join(f"w{i}" for i in range(top + 1)), 1, 1, "S", top + 1, locator="1 > para 3", context="Scope")
    short = chunker.Block("prose", "short", 1, 1, "S", 1, locator="1 > para 4")
    out = docx_chunks._within_ceiling([long, short])
    assert " ".join(c.text for c in out[:-1]) == long.text and out[-1] is short
    assert all(c.tokens <= top and c.locator == "1 > para 3" and c.context == "Scope" for c in out[:-1])

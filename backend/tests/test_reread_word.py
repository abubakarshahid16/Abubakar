"""`scripts/reread_word.py`: held Word papers read again; only added signs come in, nothing is lost, and there is a way back. Invented text."""

import importlib.util
import json
from pathlib import Path

import pytest

from app import (
    db,
    live_guard,
    submittal_review,
    technical_queries,
    technical_query_material,
    upload,
)
from app.config import settings
from tests.test_tq_nothing_unread_unsaid import _docx, _p, _run

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "reread_word.py"
OLD = "The invented lid is 50 mm thick. Cost Time"
NEW = "The invented lid is \u2265 50 mm thick. \u2612 Cost \u2610 Time"


def _box(ticked: int) -> str:
    return f'<w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:checkBox><w:default w:val="{ticked}"/></w:checkBox></w:ffData></w:fldChar></w:r>'


@pytest.fixture
def tool(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("reread_word", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "db_path", tmp_path / "invented.sqlite")
    monkeypatch.setattr(live_guard, "is_live_shaped", lambda path: False)
    db.reset_connection()
    db.init_db()
    submittal_review.ensure_schema()
    technical_queries._ensure_schema()
    yield module
    db.reset_connection()


def _sql(sql: str, *args) -> list:
    with db.connect() as conn, conn:
        return [tuple(r) for r in conn.execute(sql, args).fetchall()]


def _paper(tmp_path, stored: str, name="form.docx", *, of_a_query=True) -> str:
    import io

    body = _p(_run("The invented lid is "), '<w:r><w:sym w:font="Symbol" w:char="F0B3"/></w:r>', _run(" 50 mm thick."), _box(1), _run("Cost"), _box(0), _run("Time"))
    doc_id = upload.ingest(io.BytesIO(_docx(body)), name, split_merged=False)[0]["id"]
    _sql("DELETE FROM pages WHERE document_id=?", doc_id)
    _sql("INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES(?,1,?,?,0,0)", doc_id, stored, len(stored))
    _sql("UPDATE documents SET status='ready', page_count=1, pages_done=1 WHERE id=?", doc_id)
    if of_a_query:
        query = f"q-{name}"
        _sql("INSERT INTO technical_queries(id,subject,status,received_at,created_at,updated_at) VALUES(?,'Lid','received','d','d','d')", query)
        _sql("INSERT INTO query_messages(id,query_id,provider,provider_message_id,from_address,to_addresses,cc_addresses,subject,body,received_at,created_at) "
             "VALUES(?,?,'x',?,'a','[]','[]','Lid','See attached','d','d')", "m-" + name, query, name)  # fmt: skip
        _sql("INSERT INTO query_attachments(id,message_id,filename,media_type,size_bytes,created_at,document_id) VALUES(?,?,?,'x',1,'d',?)", "a-" + name, "m-" + name, name, doc_id)
    return doc_id


def _state(doc_id: str) -> tuple:
    return _sql("SELECT p.text, p.char_count, d.status FROM pages p JOIN documents d ON d.id = p.document_id WHERE d.id=?", doc_id)[0]


def _go(tool, tmp_path, capsys, step: str, *more: str) -> dict:
    capsys.readouterr()
    assert tool.main([step, "--db", str(settings.db_path), "--out", str(tmp_path / "work.sqlite"), *more]) == 0
    return next(iter(json.loads(capsys.readouterr().out).values()))


@pytest.mark.parametrize(("before", "after", "given", "held"), [("", "", True, False), ("Sent to COMPANY for approval", "", False, True),
                                                                 ("", "COMPANY Evaluation\n\u2612 Accepted \u2610 Rejected", True, True),
                                                                 ("", "Documents sent to COMPANY\n\u2022 Drawing A-1\n\u2022 Sheet B-2", True, False),
                                                                 ("Sent to COMPANY for approval\n\u2022 \u2612 Safety", "", False, True)])  # fmt: skip
def test_ticks_held_back_in_a_paper_read_again_are_said_to_both(tool, tmp_path, capsys, before, after, given, held):
    """Live, 28 Dec 2026: two forms lost all their ticks for the AI; the question had been prepared before the signs were read, so nobody was told."""
    doc_id = _paper(tmp_path, OLD)
    _sql("UPDATE pages SET text=? WHERE document_id=?", f"{before}\n{NEW}\n{after}", doc_id)
    with db.connect() as conn:
        written = technical_query_material.material(conn, "q-form.docx", None, room=technical_query_material.SESSION_ROOM)[0]
    told = "\n".join(r["line"] for r in technical_queries.get("q-form.docx", "u1", True, True)["attachment_reading"])
    assert ("\u2612 Cost" in written) is given
    assert ("Some ticked boxes of this form are not shown" in written) is held
    assert ("ticked boxes were not given to the AI" in told) is held


def test_the_signs_reach_the_writer_and_the_start_of_the_app_does_not_undo_them(tool, tmp_path, capsys):
    from fastapi.testclient import TestClient

    from app import main

    doc_id = _paper(tmp_path, OLD)

    def writer() -> str:
        with db.connect() as conn:
            return technical_query_material.material(conn, "q-form.docx", None, room=technical_query_material.SESSION_ROOM)[0]

    assert "\u2612 Cost" not in writer()
    _go(tool, tmp_path, capsys, "apply", "--write")
    for _ in range(2):
        with TestClient(main.app):
            pass
        assert _state(doc_id)[0] == NEW and "\u2612 Cost \u2610 Time" in writer()


def test_the_signs_come_in_and_go_out_again(tool, tmp_path, capsys):
    doc_id = _paper(tmp_path, OLD)
    assert _go(tool, tmp_path, capsys, "apply") == {"papers": 1, "pages": 1} and _state(doc_id)[0] == OLD
    assert _go(tool, tmp_path, capsys, "apply", "--write")["papers"] == 1
    assert _state(doc_id) == (NEW, len(NEW), "ready")
    assert (tmp_path / "work.sqlite").stat().st_mode & 0o777 == 0o600
    assert _go(tool, tmp_path, capsys, "apply", "--write") == {"papers that read the same": 1}
    assert _go(tool, tmp_path, capsys, "undo", "--write")["papers"] == 1
    assert _state(doc_id) == (OLD, len(OLD), "ready")
    assert _go(tool, tmp_path, capsys, "undo", "--write") == {"papers that hold their old text": 1}


def test_only_the_papers_of_a_query_are_read_again(tool, tmp_path, capsys):
    doc_id = _paper(tmp_path, OLD, of_a_query=False)
    assert _go(tool, tmp_path, capsys, "apply", "--write") == {} and _state(doc_id)[0] == OLD


@pytest.mark.parametrize(("change", "said"), [
    ("UPDATE pages SET text = text || ' A line read from its picture.' WHERE document_id=?", "papers whose new reading takes something away: left alone"),
    ("INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES(?,2,'x',1,0,0)", "papers whose new reading takes something away: left alone"),
    ("UPDATE documents SET status='stopped' WHERE id=?", "papers not ready: left alone"),
    ("UPDATE documents SET sha256='another' WHERE id=?", "papers whose file is another one: left alone"),
    ("INSERT INTO query_evidence(id,query_id,document_id,exact_quote,quote_hash,supersession_state,created_at) VALUES('e','q-form.docx',?,'lid is 50 mm','h','current','2026-12-01')",
     "papers of which a quote is kept: left alone"),
])  # fmt: skip
def test_a_paper_that_must_not_change_is_left_alone(tool, tmp_path, capsys, change, said):
    doc_id = _paper(tmp_path, OLD)
    _sql(change, doc_id)
    before = _state(doc_id)
    assert _go(tool, tmp_path, capsys, "apply", "--write") == {said: 1} and _state(doc_id) == before


def test_every_place_that_keeps_quotes_is_a_real_table_and_column(tool):
    from app import aim_review_store

    aim_review_store.ensure_schema()
    for table, column in tool.QUOTES.items():
        assert column in {r[1] for r in _sql(f"PRAGMA table_info({table})")}, table


def test_the_way_back_never_writes_over_what_came_later(tool, tmp_path, capsys):
    doc_id = _paper(tmp_path, OLD)
    _go(tool, tmp_path, capsys, "apply", "--write")
    _sql("UPDATE pages SET text='Read again by the server since.' WHERE document_id=?", doc_id)
    assert _go(tool, tmp_path, capsys, "undo", "--write") == {"papers changed since: left alone": 1}
    assert _state(doc_id)[0].startswith("Read again")


def test_a_second_better_reader_keeps_the_first_text(tool, tmp_path, capsys, monkeypatch):
    from app import extract

    doc_id = _paper(tmp_path, OLD)
    _go(tool, tmp_path, capsys, "apply", "--write")
    monkeypatch.setattr(extract, "_non_pdf_rows", lambda _path: ([(1, NEW + " \u2713 seen")], None))
    assert _go(tool, tmp_path, capsys, "apply", "--write")["papers"] == 1
    _go(tool, tmp_path, capsys, "undo", "--write")
    assert _state(doc_id)[0] == OLD


def test_a_second_run_cut_short_keeps_the_first_text_too(tool, tmp_path, capsys, monkeypatch):
    from app import extract

    doc_id = _paper(tmp_path, OLD)
    _go(tool, tmp_path, capsys, "apply", "--write")
    monkeypatch.setattr(extract, "_non_pdf_rows", lambda _path: ([(1, NEW + " \u2713 seen")], None))
    whole, calls = db.connect, []

    def cut_off():
        calls.append(1)
        raise KeyboardInterrupt

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(tool, "bring", lambda *a, _b=tool.bring, **k: (m.setattr(db, "connect", cut_off), _b(*a, **k))[1])
        m.setattr(db, "init_db", lambda *_a: None)
        _go(tool, tmp_path, capsys, "apply", "--write")
    assert calls and db.connect is whole and _state(doc_id)[0] == NEW
    _go(tool, tmp_path, capsys, "apply", "--write")
    assert _state(doc_id)[0].endswith("seen")
    _go(tool, tmp_path, capsys, "undo", "--write")
    assert _state(doc_id)[0] == OLD


def test_a_live_database_is_cleared_first(tool, tmp_path, capsys, monkeypatch):
    doc_id = _paper(tmp_path, OLD)
    monkeypatch.setattr(live_guard, "is_live_shaped", lambda path: True)

    def refuses(*_a, **_k):
        raise RuntimeError("no room for a backup")

    monkeypatch.setattr(live_guard, "prepare_live_write", refuses)
    with pytest.raises(RuntimeError):
        _go(tool, tmp_path, capsys, "apply", "--write")
    assert _state(doc_id)[0] == OLD


def test_the_file_with_the_text_never_lies_in_the_repository(tool):
    with pytest.raises(SystemExit):
        tool.main(["apply", "--db", str(settings.db_path), "--out", str(tool.REPO / "work.sqlite")])

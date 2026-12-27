"""`scripts/reread_word.py`: held Word papers read again; only added signs come in, nothing is lost, and there is a way back. Invented text."""

import importlib.util
import json
from pathlib import Path

import pytest

from app import chunker, db, live_guard, submittal_review, upload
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
    yield module
    db.reset_connection()


def _paper(tmp_path, stored: str, name="form.docx", *more: str) -> str:
    import io

    body = _p(_run("The invented lid is "), '<w:r><w:sym w:font="Symbol" w:char="F0B3"/></w:r>', _run(" 50 mm thick."), _box(1), _run("Cost"), _box(0), _run("Time"), *more)
    doc_id = upload.ingest(io.BytesIO(_docx(body)), name, split_merged=False)[0]["id"]
    with db.connect() as conn, conn:
        conn.execute("DELETE FROM pages WHERE document_id=?", (doc_id,))
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,needs_ocr,batch_no) VALUES(?,1,?,?,0,0)", (doc_id, stored, len(stored)))
        conn.execute("UPDATE documents SET status='ready', page_count=1, pages_done=1 WHERE id=?", (doc_id,))
    chunker.chunk_document(doc_id, force=True)
    with db.connect() as conn, conn:
        conn.execute("UPDATE documents SET status='ready' WHERE id=?", (doc_id,))
    return doc_id


def _state(doc_id: str) -> tuple[str, str]:
    with db.connect() as conn:
        return (conn.execute("SELECT text FROM pages WHERE document_id=?", (doc_id,)).fetchone()[0],
                " ".join(r[0] for r in conn.execute("SELECT text FROM chunks WHERE document_id=? ORDER BY rowid", (doc_id,))))  # fmt: skip


def _go(tool, tmp_path, capsys, step: str, *more: str) -> dict:
    capsys.readouterr()
    assert tool.main([step, "--db", str(settings.db_path), "--out", str(tmp_path / "work.sqlite"), *more]) == 0
    return next(iter(json.loads(capsys.readouterr().out).values()))


def test_the_signs_come_in_with_their_passages_and_go_out_again(tool, tmp_path, capsys):
    doc_id = _paper(tmp_path, OLD)
    assert _go(tool, tmp_path, capsys, "apply") == {"papers": 1, "pages": 1} and _state(doc_id)[0] == OLD
    assert _go(tool, tmp_path, capsys, "apply", "--write")["papers"] == 1
    page, passages = _state(doc_id)
    assert page == NEW and "\u2612 Cost" in passages
    assert _go(tool, tmp_path, capsys, "apply", "--write") == {"papers that read the same": 1}
    assert _go(tool, tmp_path, capsys, "undo", "--write")["papers"] == 1
    page, passages = _state(doc_id)
    assert page == OLD and "\u2612" not in passages


def test_a_paper_that_would_lose_words_is_left_alone(tool, tmp_path, capsys):
    doc_id = _paper(tmp_path, OLD + " A line read from its picture.")
    assert _go(tool, tmp_path, capsys, "apply", "--write") == {"papers whose new reading takes something away: left alone": 1}
    assert _state(doc_id)[0].endswith("from its picture.")


def test_a_paper_that_cannot_be_cut_keeps_its_text_and_a_run_cut_short_goes_on(tool, tmp_path, capsys, monkeypatch):
    doc_id = _paper(tmp_path, OLD)
    whole = chunker.chunk_document

    def fails(exc):
        def cut(*_a, **_k):
            raise exc

        return cut

    monkeypatch.setattr(chunker, "chunk_document", fails(ValueError("no")))
    assert _go(tool, tmp_path, capsys, "apply", "--write") == {"papers that could not be cut again: old text stays": 1}
    assert _state(doc_id)[0] == OLD
    monkeypatch.setattr(chunker, "chunk_document", fails(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        _go(tool, tmp_path, capsys, "apply", "--write")
    monkeypatch.setattr(chunker, "chunk_document", whole)
    assert _go(tool, tmp_path, capsys, "apply", "--write")["papers"] == 1
    assert _state(doc_id)[0] == NEW and "\u2612 Cost" in _state(doc_id)[1]


def test_the_file_with_the_text_never_lies_in_the_repository(tool):
    with pytest.raises(SystemExit):
        tool.main(["apply", "--db", str(settings.db_path), "--out", str(tool.REPO / "work.sqlite")])

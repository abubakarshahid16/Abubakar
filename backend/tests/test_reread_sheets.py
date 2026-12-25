"""`scripts/reread_sheets.py`: sheets read again beside the running app; nothing read before is lost, and there is a way back."""

import importlib.util
import json
import sqlite3
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import chunker, db, fts_index, live_guard, ocr, stored_paths, submittal_review
from app.chunker import chunk_document
from app.config import settings
from app.extract import extract_document
from app.main import app

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "reread_sheets.py"
OLD = "SHALL BE CHECKED AT SITE\nPUMP P-1178 STANDS HERE\nBEFORE ANY WORK BEG"
NEW = "1. ALL LEVELS SHALL BE CHECKED AT SITE\nBEFORE ANY WORK BEGINS"


@pytest.fixture
def tool():
    spec = importlib.util.spec_from_file_location("reread_sheets", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _drawn(path: Path) -> Path:
    """A sheet of A0 size drawn with lines, its words not in the text layer."""
    with pymupdf.open() as doc:
        page = doc.new_page(width=3370, height=2384)
        shape = page.new_shape()
        for i in range(400):
            shape.draw_line((300 + i % 40, 300 + i), (400 + i % 40, 300 + i))
        shape.finish(color=(0.8, 0.8, 0.8), width=0.1)
        shape.commit()
        doc.save(path)
    return path


class Here:
    """The recognition process, in this process."""

    def __init__(self, _workers=1):
        pass

    def submit(self, call, *args):
        class Done:
            def result(self):
                return call(*args)

        return Done()

    def shutdown(self):
        pass


@pytest.fixture
def sheet(tmp_path, monkeypatch):
    """One drawn sheet and one plain page of another paper, both recognised before the repair. The reader is a stand-in."""
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "library.sqlite")
    monkeypatch.setattr(live_guard, "is_live_shaped", lambda path: False)
    monkeypatch.setattr(stored_paths, "recognition_pool", Here)
    db.reset_connection()
    db.init_db()
    submittal_review.ensure_schema()
    fts_index.ensure_schema()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    plain = tmp_path / "plain.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72, 72), "Gates shall open outwards, away from the quay.")
        doc.save(plain)
    ids = []
    for path in (_drawn(tmp_path / "sheet.pdf"), plain):
        with path.open("rb") as fh:
            ids.append(TestClient(app).post("/api/documents", files={"file": (path.name, fh, "application/pdf")}).json()["document"]["id"])
        extract_document(ids[-1])
        ocr._commit_batch(ids[-1], 0, [(1, OLD, 0.9, 0.7, 3, 0, 1.0, 0, "", None)], "old reader")
        chunk_document(ids[-1])
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status = 'ready'")
    read = {"text": NEW, "error": None, "asked": 0}

    def recognise(_path, _sha, pages):
        read["asked"] += 1
        return [(pages[0], read["text"], 0.99, 0.95, 2, 0, 1.5, 0, "", read["error"], None)]

    monkeypatch.setattr(ocr, "recognise_batch", recognise)
    yield ids[0], tmp_path / "work.sqlite", read
    db.reset_connection()


def _run(tool, step, work, *more):
    args = [step, "--out", str(work)] + ([] if step == "report" else ["--db", str(settings.db_path)])
    return tool.main([*args, *more])


def _held(doc_id):
    return dict(db.connect().execute("SELECT * FROM page_ocr WHERE document_id = ?", (doc_id,)).fetchone())


def _passages(doc_id):
    return " ".join(r[0] for r in db.connect().execute("SELECT text FROM chunks WHERE document_id = ?", (doc_id,)))


def test_nothing_that_was_read_before_is_lost(tool):
    state, text, gained, kept = tool.judged(NEW, OLD)
    assert state == "better" and text.startswith(NEW) and "P-1178" in text
    assert kept == 1 and gained >= 3, "the cut piece BEG is part of BEGINS now and is not kept"
    assert tool.words(OLD) - {"beg"} <= tool.words(text)
    # a number inside a longer one is another number
    assert "P-12" in tool.judged("PUMP P-1234 AND TANK", "P-12")[1].split("\n")
    assert tool.judged("", OLD)[0] == "same" and tool.judged(OLD, OLD)[0] == "same"


def test_reading_leaves_the_database_alone_and_goes_on_where_it_was(tool, sheet, capsys):
    doc_id, work, read = sheet
    before = [tuple(r) for r in db.connect().execute("SELECT * FROM page_ocr ORDER BY document_id")]
    assert _run(tool, "read", work) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["pages"] == {"better": 1, "no_sheet": 1} and said["finished"] and read["asked"] == 1
    assert [tuple(r) for r in db.connect().execute("SELECT * FROM page_ocr ORDER BY document_id")] == before
    assert _run(tool, "read", work) == 0 and read["asked"] == 1  # nothing is read twice
    assert "CHECKED" not in capsys.readouterr().out
    assert work.stat().st_mode & 0o077 == 0
    del doc_id


def test_better_pages_come_in_with_their_passages_and_go_out_again(tool, sheet, capsys):
    doc_id, work, _read = sheet
    old = _held(doc_id)
    _run(tool, "read", work)
    _run(tool, "apply", work)  # only counts
    assert _held(doc_id) == old
    _run(tool, "apply", work, "--write")
    new = _held(doc_id)
    assert new["text"].startswith(NEW) and "P-1178" in new["text"] and new["char_count"] == len(new["text"])
    assert new["model"] == ocr.model_signature() and new["batch_no"] == old["batch_no"]
    assert "ALL LEVELS SHALL BE CHECKED" in _passages(doc_id)
    assert db.connect().execute("SELECT status FROM documents WHERE id = ?", (doc_id,)).fetchone()[0] == "indexing_keyword"
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status = 'ready'")
    _run(tool, "undo", work, "--write")
    assert _held(doc_id) == old and "ALL LEVELS" not in _passages(doc_id)
    capsys.readouterr()
    _run(tool, "report", work)
    assert json.loads(capsys.readouterr().out)["brought_in"] == 0


def test_a_page_that_changed_since_is_left_alone(tool, sheet, capsys):
    doc_id, work, _read = sheet
    _run(tool, "read", work)
    with db.connect() as conn:
        conn.execute("UPDATE page_ocr SET text = 'read by someone else' WHERE document_id = ?", (doc_id,))
    capsys.readouterr()
    _run(tool, "apply", work, "--write")
    assert json.loads(capsys.readouterr().out)["brought in"] == {"pages changed since: left alone": 1}
    assert _held(doc_id)["text"] == "read by someone else"


def test_a_failed_reading_and_a_paper_that_cannot_be_cut_keep_the_old_text(tool, sheet, monkeypatch):
    doc_id, work, read = sheet
    read["error"] = "RuntimeError: x"
    _run(tool, "read", work)
    with sqlite3.connect(work) as held:
        assert held.execute("SELECT state FROM sheets WHERE document_id = ?", (doc_id,)).fetchone()[0] == "failed"
        held.execute("DELETE FROM sheets")
    read["error"] = None
    _run(tool, "read", work)
    old = _held(doc_id)

    def broken(*_a, **_k):
        raise ValueError("no")

    monkeypatch.setattr(chunker, "chunk_document", broken)
    _run(tool, "apply", work, "--write")
    assert _held(doc_id) == old


def test_the_file_with_the_text_never_lies_in_the_repository(tool, sheet):
    with pytest.raises(SystemExit):
        _run(tool, "read", SCRIPT.parent / "work.sqlite")

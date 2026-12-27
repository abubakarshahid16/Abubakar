"""`scripts/reread_sheets.py`: sheets read again beside the running app; nothing read before is lost, and there is a way back."""

import importlib.util
import json
import sqlite3
import subprocess
import sys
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
            def result(self, timeout=None):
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
    monkeypatch.setenv("DATA_DIR", str(tmp_path))  # the tool sets both for its helpers: put back after the test
    monkeypatch.setenv("OCR_MODEL_DIR", str(settings.ocr_model_dir))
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
    assert set(tool.words(OLD)) - {"beg"} <= set(tool.words(text))
    # a number inside a longer one is another number
    for new, old in (
        ("DESIGN TEMP 35 C AND MORE", "DESIGN TEMP 85 C"), ("DISTANCE 15 M TO FENCE", "DISTANCE 1.5 M"), ("V-20 VALVE", "V-2"),
        ("ELEVATION 451", "EL 45"), ("12.5 PERCENT", "12,5 %"), ("TEMP 200 HERE", "TEMP -200"),
        ("SEE NOTES FOR VALVE OPENING", "DO NOT OPEN VALVE"), ("SEE NOTES", "DO NOT"), ("DO NOTE THE", "DO NOT"),
        ("SET AT 35 C\nROOM 85", "SET AT 85 C"), ("DO OPEN VALVE\nNOT USED", "DO NOT OPEN VALVE"), ("GAP 5 MM", "GAP .5 MM"), (">5 BAR", "<5 BAR"),
        ("FROM 20 C", "FROM - 20 C"), ("LEVEL 20", "LEVEL \u00b1 20"), ("VALVE FAILS SHUT\nOPENING", "VALVE FAILS OPEN"), ("OPENING", "OPEN"),
        ("DETAIL B", "DETAIL A"),
    ):  # fmt: skip
        assert tool.OTHER + old in tool.judged(new + " AND MORE WORDS", old)[1].split("\n"), old
    assert tool.OTHER + "P-12" in tool.judged("PUMP P-1234 AND TANK", "P-12")[1].split("\n")
    assert tool.judged("", OLD)[0] == "same" and tool.judged(OLD, OLD)[0] == "same"


def test_an_old_line_that_is_only_spelled_otherwise_goes_and_every_other_one_is_marked(tool):
    new = "ALL FOUNDATION BOLTS SHALL BE GALVANIZED\nPUMP P-101A\nVALVE TYPE A FAILS CLOSED\nINLET PRESSURE 5 BARG"
    text, kept = tool.with_what_is_missing(new, "ALL FOUNDATI0N BOLTS SHALL BE GALVANIZED\nALL FOUNDATON BOLTS SHALL BE GALVANISED")
    assert kept == 1 and text.endswith("\n[other reading] ALL FOUNDATI0N BOLTS SHALL BE GALVANIZED"), "a word with a digit counts as it stands"
    for old in ("PUMP P-101B", "VALVE TYPE B FAILS CLOSED", "OUTLET PRESSURE 5 BARG", "INLET PRESSURE 6 BARG", "ALL BOLTS SHALL BE GALVANIZED", "ALL FOUNDATION BOLT SHALL BE GALVANIZED"):
        assert tool.with_what_is_missing(new, old) == (new + "\n" + tool.OTHER + old, 1), old
    assert tool.with_what_is_missing("FOR UNITA ONLY", "FOR UNITB ONLY")[1] == 1
    assert tool.with_what_is_missing(new, "INLETPRESSURE 5BARG")[1] == 0, "only the spaces differ"
    for read, old in (
        ('LINE 11/2" DRAIN', 'LINE 1 1/2" DRAIN'), ("SET AT 15 BAR", "SET AT 1. 5 BAR"), ("1025 40", "10 25 40"), ("4-20 MA", "4 -20 MA"),
        ("SWITCH PDAHH", "SWITCH PDSHH"),
    ):  # fmt: skip
        assert tool.with_what_is_missing(read, old)[1] == 1, old
    assert tool.judged("SIZE 8 BOLT", "SIZE 6 BOLT")[0] == "better", "one mended digit is worth a page"
    # read once more, the mark does not grow
    assert tool.with_what_is_missing(new, tool.OTHER + "PUMP P-101B") == (new + "\n" + tool.OTHER + "PUMP P-101B", 1)


def test_a_paper_a_person_or_review_relies_on_is_left_alone(tool, sheet, monkeypatch):
    doc_id, work, _read = sheet
    old = _held(doc_id)
    _run(tool, "read", work)
    assert tool._relied_on(settings.db_path, doc_id) is False
    monkeypatch.setattr(tool, "_relied_on", lambda *_a: True)
    _run(tool, "apply", work, "--write")
    assert _held(doc_id) == old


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


def test_a_run_cut_short_is_put_right_by_the_next_one(tool, sheet, monkeypatch, capsys):
    """The power goes between the new rows and the passages, or after the passages: the paper is never left half changed for good."""
    doc_id, work, _read = sheet
    _run(tool, "read", work)
    old, whole = _held(doc_id), chunker.chunk_document
    for after_the_passages in (False, True):

        def dies(*a, after=after_the_passages, **k):
            if after:
                whole(*a, **k)
            raise KeyboardInterrupt

        monkeypatch.setattr(chunker, "chunk_document", dies)
        with pytest.raises(KeyboardInterrupt):
            _run(tool, "apply", work, "--write")
        assert _held(doc_id)["text"] != old["text"]
        monkeypatch.setattr(chunker, "chunk_document", whole)
        _run(tool, "undo", work, "--write")
        assert _held(doc_id) == old and "ALL LEVELS" not in _passages(doc_id)
    monkeypatch.setattr(chunker, "chunk_document", dies)
    with pytest.raises(KeyboardInterrupt):
        _run(tool, "apply", work, "--write")
    monkeypatch.setattr(chunker, "chunk_document", whole)
    _run(tool, "apply", work, "--write")
    assert _held(doc_id)["text"].startswith(NEW) and "ALL LEVELS" in _passages(doc_id)
    _run(tool, "undo", work, "--write")  # at once, before the server has finished the paper
    assert _held(doc_id) == old


def test_a_later_reading_never_writes_over_the_old_text_of_a_page_brought_in(tool, sheet, monkeypatch):
    doc_id, work, read = sheet
    old = _held(doc_id)
    _run(tool, "read", work)
    _run(tool, "apply", work, "--write")
    with db.connect() as conn:
        conn.execute("UPDATE documents SET status = 'ready'")
    monkeypatch.setattr(ocr, "model_signature", lambda: "a reader after this one")
    _run(tool, "read", work)
    assert read["asked"] == 1
    _run(tool, "undo", work, "--write")
    assert _held(doc_id) == old


def test_a_reader_that_is_not_there_is_no_finished_page(tool, sheet, monkeypatch):
    doc_id, work, read = sheet
    read["error"] = "engine_unavailable"
    _run(tool, "read", work)
    _run(tool, "read", work)
    assert read["asked"] == 2, "a failed page is read again by the next run"
    monkeypatch.setattr(tool, "FAILURES_IN_A_ROW", 1)
    with pytest.raises(SystemExit):
        _run(tool, "read", work)
    monkeypatch.setattr(settings, "ocr_sheet_rec_model", "not_here.onnx")
    with pytest.raises(SystemExit):
        _run(tool, "read", work)
    del doc_id


def test_a_page_that_hangs_is_ended_and_the_next_one_gets_a_fresh_process(tool, sheet, monkeypatch):
    doc_id, work, _read = sheet
    ended = []

    class Hangs(Here):
        def submit(self, _call, *_args):
            class Never:
                def result(self, timeout=None):
                    assert timeout == tool.ONE_PAGE
                    raise TimeoutError

            return Never()

    monkeypatch.setattr(stored_paths, "recognition_pool", Hangs)
    monkeypatch.setattr(tool, "_end", ended.append)
    _run(tool, "read", work)
    with sqlite3.connect(work) as held:
        assert held.execute("SELECT state FROM sheets WHERE document_id = ?", (doc_id,)).fetchone()[0] == "failed" and len(ended) == 1


def test_parts_side_by_side_read_every_page_once(tool, sheet):
    pages = [(f"paper-{d}", n) for d in range(30) for n in range(1, 12)]
    owners = [[i for i in range(1, 8) if tool._mine(d, n, (i, 7))] for d, n in pages]
    assert all(len(o) == 1 for o in owners) and {o[0] for o in owners} == set(range(1, 8))
    _doc_id, work, read = sheet
    for i in (1, 2, 3):
        assert _run(tool, "read", work, "--part", f"{i}/3") == 0
    assert read["asked"] == 1
    with sqlite3.connect(work) as held:
        assert held.execute("SELECT COUNT(*) FROM sheets").fetchone()[0] == 2, "the sheet and the plain page"
    with pytest.raises(SystemExit):
        _run(tool, "read", work, "--part", "4/3")


def test_a_fresh_helper_process_finds_the_data_folder_of_the_copy(tool, tmp_path, monkeypatch):
    """A helper starts anew and reads its own settings: with only --db it looked in the default folder and found no file."""
    copy = tmp_path / "copy" / "data"
    copy.mkdir(parents=True)
    (copy / "sheet.pdf").touch()
    for name in ("DATA_DIR", "OCR_MODEL_DIR"):
        monkeypatch.setenv(name, "to be put back")
        monkeypatch.delenv(name)
    monkeypatch.setattr(settings, "data_dir", settings.data_dir)
    tool._tell_helpers(copy / "library.sqlite")
    asks = "from app import stored_paths; from app.config import settings; print(stored_paths.local('/Users/other/data/sheet.pdf'), settings.ocr_model_dir, sep=chr(10))"
    said = subprocess.run([sys.executable, "-c", asks], cwd=Path(tool.__file__).parent.parent / "backend", capture_output=True, text=True, check=True, timeout=60).stdout  # fmt: skip
    assert said.split("\n")[:2] == [str(copy / "sheet.pdf"), str(settings.ocr_model_dir.resolve())]


def test_without_the_pdfs_it_stops_with_one_clear_message(tool, sheet):
    _doc_id, work, read = sheet
    for one in settings.upload_dir.rglob("*.pdf"):
        one.rename(one.with_suffix(".away"))
    with pytest.raises(SystemExit, match="2 of 2 PDFs are not here"):
        _run(tool, "read", work)
    assert read["asked"] == 0

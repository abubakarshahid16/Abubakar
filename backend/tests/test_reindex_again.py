"""`scripts/reindex_chunking.py --again`: a named document is read again although nothing about its stored text looks changed."""

import importlib.util
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import db, fts_index, live_guard, number_pictures, submittal_review
from app.chunker import chunk_document
from app.config import settings
from app.extract import extract_document
from app.main import app

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "reindex_chunking.py"
SENTENCES = [
    "Gates shall open outwards, away from the quay.",
    "Gates shall be painted yellow all round the edge.",
]


@pytest.fixture
def tool():
    spec = importlib.util.spec_from_file_location("reindex_chunking", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def paper(tmp_path, monkeypatch):
    """A paper with pictured clause numbers that was read before the app could read them."""
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "db_path", tmp_path / "again.sqlite")
    monkeypatch.setattr(live_guard, "is_live_shaped", lambda path: False)
    db.reset_connection()
    db.init_db()
    submittal_review.ensure_schema()
    fts_index.ensure_schema()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        page = doc.new_page()
        for n, words in enumerate(SENTENCES):
            y = 120 + n * 40
            page.insert_text((120, y), words, fontsize=10)
            with pymupdf.open() as small:
                small.new_page(width=20, height=12).insert_text(
                    (1, 9.5), f"6.{n + 1}", fontsize=10
                )
                picture = small[0].get_pixmap(dpi=200)
            page.insert_image(pymupdf.Rect(80, y - 9.5, 100, y + 2.5), pixmap=picture)
        doc.save(tmp_path / "gates.pdf")
    with (tmp_path / "gates.pdf").open("rb") as fh:
        doc_id = (
            TestClient(app)
            .post(
                "/api/documents", files={"file": ("gates.pdf", fh, "application/pdf")}
            )
            .json()["document"]["id"]
        )
    extract_document(doc_id)
    with db.connect() as conn:  # as it was stored before
        conn.execute("UPDATE pages SET text = ?", (number_pictures.without(_text()),))
    chunk_document(doc_id)
    yield doc_id
    db.reset_connection()


def _text() -> str:
    return db.connect().execute("SELECT text FROM pages").fetchone()[0]


def test_a_named_paper_is_read_again_and_its_passages_get_the_numbers(
    tool, paper, tmp_path
):
    assert "6.1" not in _text()
    assert tool.main(["--db", str(settings.db_path), "--apply", "--doc", paper]) == 0
    assert "6.1" not in _text()  # it is not stale, so without --again nothing happens
    names = tmp_path / "ids.txt"
    names.write_text(paper + "\n")
    assert (
        tool.main(
            [
                "--db",
                str(settings.db_path),
                "--apply",
                "--again",
                "--docs-file",
                str(names),
            ]
        )
        == 0
    )
    assert "6.1" in _text()
    passages = " ".join(
        r[0]
        for r in db.connect().execute(
            "SELECT COALESCE(section, '') || ' ' || text FROM chunks"
        )
    )
    assert (
        "6.1" in passages and "6.2" in passages and number_pictures.MARK not in passages
    )


def test_again_never_means_every_paper(tool, paper):
    with pytest.raises(SystemExit):
        tool.main(["--db", str(settings.db_path), "--apply", "--again"])


def test_a_wrong_name_or_an_empty_list_is_said_before_anything_is_written(tool, paper, tmp_path):
    names = tmp_path / "ids.txt"
    names.write_text("\n")
    for more in (["--docs-file", str(names)], ["--again", "--doc", paper, "--doc", "doc_nowhere"]):
        with pytest.raises(SystemExit):
            tool.main(["--db", str(settings.db_path), "--apply", *more])
    assert "6.1" not in _text()


def test_the_record_of_a_later_stage_stays_and_a_paper_without_a_reading_job_is_left_out(tool, paper, capsys):
    again = ["--db", str(settings.db_path), "--apply", "--again", "--doc", paper]
    with db.connect() as conn:
        conn.execute("INSERT INTO jobs (id, document_id, stage, state, started_at, updated_at) VALUES ('later', ?, 'extract_requirements', 'done', '2099', '2099')", (paper,))
    assert tool.main(again) == 0 and "6.1" in _text()
    assert tuple(db.connect().execute("SELECT stage, state FROM jobs WHERE id = 'later'").fetchone()) == ("extract_requirements", "done")
    with db.connect() as conn:
        conn.execute("DELETE FROM jobs WHERE id != 'later'")
    capsys.readouterr()
    assert tool.main(again) == 0 and "it has no reading job" in capsys.readouterr().out

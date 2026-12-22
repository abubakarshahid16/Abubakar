"""A technical query's diagrams (owner, 22 Dec 2026: "it should also be able to read diagrams"). Invented drawings only; no model, no network.

Live finding: a query page's diagram reached the reader 460 px wide; two crossed-out materials were listed as if they applied and a small
label was not read; the reply writer could not look closer."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pymupdf
import pytest
from PIL import Image

from app import agentic_rag, db
from app import document_parts as DP
from app import part_reading as PR
from app import technical_query_agent as TA
from app.aim_review import figure_pages as FP
from app.config import settings
from tests.test_wp009_tq_agent import App, _doc, _finish, library, storage  # noqa: F401 - the fixtures


def _size(png: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(png)).size


def _pdf(path, *, picture=None, drawn=False, size=(595, 842)):
    pdf = pymupdf.open()
    page = pdf.new_page(width=size[0], height=size[1])
    page.insert_text((60, 60), "Invented query text that code reads from the page by itself.")
    if picture:
        out = io.BytesIO()
        Image.effect_noise(picture, 60).save(out, format="PNG")
        page.insert_image(pymupdf.Rect(60, 200, 300, 380), stream=out.getvalue())
    if drawn:
        for k in range(40):
            page.draw_line((50 + 10 * k, 120), (90 + 10 * k, 300))
    pdf.save(str(path))
    pdf.close()
    return path


def test_a_diagram_on_a_page_is_also_given_on_its_own_at_its_own_detail(tmp_path):
    path = _pdf(tmp_path / "a.pdf", picture=(1000, 750))
    whole_width = _size(FP._png(path, 1))[0] * 240 / 595  # what the diagram gets inside the whole page
    parts = FP.close_ups(path, 1)
    assert len(parts) == 1 and _size(parts[0])[0] > 900 > 1.8 * whole_width


def test_a_large_drawn_sheet_is_given_in_three_larger_parts_and_a_small_plain_picture_is_not_enlarged(tmp_path):
    parts = FP.close_ups(_pdf(tmp_path / "s.pdf", drawn=True, size=(2384, 1684)), 1)
    assert len(parts) == 3 and all(max(_size(p)) <= PR.MAX_EDGE_PX for p in parts)
    assert FP.close_ups(_pdf(tmp_path / "low.pdf", picture=(300, 225)), 1) == []  # its own detail is all on the whole page already


def test_a_turned_page_gives_its_diagram_and_a_turned_scan_its_three_parts(tmp_path):
    def turned(name, **kw):
        pdf = pymupdf.open(str(_pdf(tmp_path / f"0{name}", **kw)))
        pdf[0].set_rotation(90)
        pdf.save(str(tmp_path / name))
        return tmp_path / name

    parts = FP.close_ups(turned("r.pdf", picture=(1000, 750)), 1)
    assert len(parts) == 1
    picture = Image.open(io.BytesIO(parts[0])).convert("L")
    assert picture.height > picture.width and picture.getextrema()[0] < 80  # the turned diagram itself, not blank paper
    pdf = pymupdf.open()
    out = io.BytesIO()
    Image.effect_noise((2400, 3400), 60).save(out, format="JPEG")
    pdf.new_page(width=842, height=1191).insert_image(pymupdf.Rect(0, 0, 842, 1191), stream=out.getvalue())
    pdf[0].set_rotation(90)
    pdf.save(str(tmp_path / "scan.pdf"))
    assert len(FP.close_ups(tmp_path / "scan.pdf", 1)) == 3


class _Reader:
    close_ups = True

    def __init__(self, answer):
        self.meter, self.asked, self.answer = SimpleNamespace(calls=[]), [], answer

    def ask(self, *, system, images, **_kw):
        self.asked.append((system, images))
        if isinstance(self.answer, Exception):
            raise self.answer
        self.meter.calls.append(SimpleNamespace(model="claude-invented"))
        return self.answer


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "d.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    path = _pdf(tmp_path / "q.pdf", picture=(1000, 750))
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('q','q.pdf','sha',1,?,'ready','x',1)", (str(path),))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('q',1,'Invented query text that code reads.',36,0)")
    yield path
    db.reset_connection()


def _read(path, reader):
    paper = SimpleNamespace(pages={1: "Invented query text that code reads from the page."})
    with db.connect() as conn:
        FP.read(conn, "q", path, paper, reader, "sha", True)
        return next(iter(DP.of(conn, "q", "sha")), None)


def test_the_reader_gets_the_whole_page_and_its_parts_and_is_told_to_report_crossed_out_words(page):
    reader = _Reader({"kind": "drawing", "reading": "CROSSED OUT: alloy X", "not_understood": ""})
    row = _read(page, reader)
    system, images = reader.asked[0]
    assert len(images) == 2 and "crossed out" in system and "no longer apply" in system and "SAME page drawn larger" in system
    assert "CROSSED OUT: alloy X" in row["text"] and FP.CLOSE_TAG in row["model"]
    _read(page, reader)
    assert len(reader.asked) == 1  # read once


def test_an_older_reading_is_made_again_once_and_stands_when_the_app_does_not_answer(page):
    with db.connect() as conn:
        DP.put(conn, "q", FP.KIND, 1, method=DP.CLAUDE_MCP, state=DP.READ, text="older words", page_no=1, model="m", file_sha256="sha")
    row = _read(page, _Reader(RuntimeError("away")))
    assert row["state"] == DP.READ and row["text"] == "older words"
    row = _read(page, _Reader({"kind": "drawing", "reading": "newer words", "not_understood": ""}))
    assert "newer words" in row["text"]
    plain = _Reader({"kind": "drawing", "reading": "x", "not_understood": ""})
    plain.close_ups = False  # a review's reader: as before, a reading is final
    _read(page, plain)
    assert plain.asked == []


@pytest.fixture
def looking(library, monkeypatch, tmp_path):  # noqa: F811
    item, readable = library
    path = _pdf(tmp_path / "own.pdf", picture=(1000, 750))
    _doc("own", str(path), "own attachment text")
    _doc("other", str(path), "somebody else's attachment")
    monkeypatch.setattr(agentic_rag, "app_lane", lambda provider: True)
    monkeypatch.setattr(TA.Investigation, "may_hand_picture", lambda self, doc: True)

    def run(rounds):
        app = App(rounds)
        agent = TA.Investigation(item["id"], item["ready"]["question"] if item.get("ready") else "q", allowed=readable, user_id="u1", item=item,
                                 attachment_documents=frozenset({"own", "other"}), own=frozenset({"own"}), material="m", provider=app)  # fmt: skip
        return agent.run([]), app

    return run


def test_the_look_through_may_look_at_the_querys_own_diagram_and_never_at_another_querys(looking):
    seen = {"points": [], "pictures_seen": [{"document_id": "own", "page": 1, "shows": "CROSSED OUT: alloy X. Line A joins vessel V-1."},
                                            {"document_id": "other", "page": 1, "shows": "never looked at"},
                                            {"document_id": "own", "page": 7, "shows": "never looked at"}]}  # fmt: skip
    result, app = looking([[("look_at_page", {"document_id": "own", "page": 1, "grid": 2, "parts": [1]})],
                           [("look_at_page", {"document_id": "other", "page": 1})], [("finish", seen)], [("finish", seen)]])  # fmt: skip
    assert result.pictures == 1 and "own" in app.seen[-1]["carried"] and "other" not in app.seen[-1]["carried"]
    text = result.pictures_text()
    assert "CROSSED OUT: alloy X" in text and "AI visual reading" in text and "never looked at" not in text


def test_a_library_page_looked_at_is_context_never_a_numbered_source(looking, tmp_path):
    with db.connect() as conn:
        conn.execute("UPDATE documents SET stored_path=(SELECT stored_path FROM documents WHERE id='own') , filename='spec.pdf' WHERE id='spec'")
    result, _app = looking([[("look_at_page", {"document_id": "spec", "page": 1})], [_finish([])], [_finish([])]])
    assert result.pictures == 1 and result.evidence_ids == [] and result.context_read >= 1

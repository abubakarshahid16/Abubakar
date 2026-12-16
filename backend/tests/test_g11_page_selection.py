"""Goal 11 steps 1 and 2 (16 Dec 2026): a drawing sheet is chosen PER PAGE from the page's own features (`drawing_sheet`), and a sheet
whose text is drawn as lines (no text layer) is read for its lines with recognised word boxes (`pid_graph_store.recognised_words`).
Every drawing and page here is INVENTED and made with PyMuPDF; the recogniser is replaced by invented word boxes. No model, no
socket, no paid call.

Acceptance points:
  S1 a large or landscape vector sheet with no text layer is selected; a picture-only sheet is selected; a text page that mentions a
     P&ID and holds tags is NOT selected; P&ID words or tags in the RECOGNISED text count like the text layer's;
  S2 a long document with a drawing sheet deep inside (no text layer, past page 20, no tag in the text layer anywhere): the idle
     look finds it, records the document as a drawing by that sheet only, and the line reader reads that page only;
  S3 a long text document is still "not a drawing", keeps no tag and holds no sheet;
  O1 recognised lines become word boxes in proportion to their characters (an upright line top to bottom);
  O2 a sheet with its text drawn as lines reads as the same graph as its text-layer twin when the recognised words are given; the
     graph says its words came from recognised text, kept and served by the store; without them it is no P&ID page (never a guess);
  O3 the way-back switch PID_OCR_WORDS_ENABLED=false asks the recogniser nothing; a review (`read_file` without `ocr_words`) never
     asks it either.
"""

from __future__ import annotations

import pymupdf
import pytest

from app import db
from app import drawing_sheet as DS
from app import drawing_tags as D
from app import pid_graph as G
from app import pid_graph_store as S
from app.config import settings
from tests import test_pid_graph as TP

SHEET_W, SHEET_H = 1190, 842  # A3 landscape


def _frame(page):
    """A sheet's border and a hatched title-block corner, away from the symbols: lines enough to be a drawing sheet."""
    page.draw_rect(pymupdf.Rect(20, 20, SHEET_W - 20, SHEET_H - 20))
    for i in range(120):
        page.draw_line((900 + 2 * i, 760), (900 + 2 * i, 800))


def _sheet(path, *, text: bool):
    """An invented P&ID sheet (`test_pid_graph.pid`); with `text=False` its text is not in a text layer (drawn as lines on a real
    sheet): nothing of it can be read from the page's text."""
    doc = pymupdf.open()
    page = doc.new_page(width=SHEET_W, height=SHEET_H)
    keep = TP._text
    if not text:
        TP._text = lambda *a, **k: None
    try:
        TP.pid(page)
    finally:
        TP._text = keep
    _frame(page)
    doc.save(str(path))


def _words_of(path) -> list[tuple]:
    with pymupdf.open(str(path)) as pdf:
        return [tuple(w[:5]) for w in pdf.load_page(0).get_text("words")]


def _lines_of(words: list[tuple]) -> list[tuple]:
    """Recognised LINES as the recogniser gives them (text, box): here each word its own line."""
    return [(w[4], (w[0], w[1], w[2], w[3])) for w in words]


# ------------------------------------------------------------------ S1: the page decision


def _features(page, ocr_text: str = "") -> DS.Features:
    return DS.measure(page, None, ocr_text)


def test_s1_a_vector_sheet_with_no_text_layer_and_a_picture_sheet_are_selected_a_text_page_is_not(tmp_path):
    _sheet(tmp_path / "lines.pdf", text=False)
    with pymupdf.open(str(tmp_path / "lines.pdf")) as pdf:
        f = _features(pdf.load_page(0))
    assert f.text_chars == 0 and f.items >= DS.SOME_ITEMS and DS.decide(f) == DS.SHEET

    pic = pymupdf.open()
    TP.scan(pic.new_page(width=SHEET_W, height=SHEET_H))  # a picture over the whole sheet
    assert DS.decide(_features(pic.load_page(0))) == DS.SHEET

    spec = pymupdf.open()
    page = spec.new_page()  # A4 portrait: a specification page that MENTIONS a P&ID and names tags
    y = 60
    for _ in range(40):
        page.insert_text((40, y), "The invented pump P-101A, vessel V-2001 and exchanger E-301 are shown on the P&ID of the unit.",
                         fontsize=7)  # fmt: skip
        y += 18
    f = _features(page)
    assert f.pid_words and f.tags >= 3 and f.text_words > DS.SPARSE_WORDS
    assert DS.decide(f) is None

    blank = pymupdf.open()
    assert DS.decide(_features(blank.new_page(width=SHEET_W, height=SHEET_H))) is None  # an empty landscape page is no sheet


def test_s1_pid_words_and_tags_in_the_recognised_text_count_like_the_text_layers():
    base = {"width": 595.0, "height": 842.0, "items": 6000, "picture_share": 0.0, "text_chars": 0, "text_words": 0}  # A4 portrait, drawn, no text
    assert DS.decide(DS.Features(**base)) is None  # A4 portrait, nothing known of its text: no reason to say it is a sheet
    assert DS.decide(DS.Features(**base, ocr_chars=40, pid_words=True)) == DS.PID_WORDS
    assert DS.decide(DS.Features(**base, ocr_chars=40, tags=3)) == DS.TAGS
    with_text = dict(base, text_chars=3000, text_words=500, items=300)  # a text page with a small figure and P&ID words
    assert DS.decide(DS.Features(**with_text, pid_words=True, tags=5)) is None
    form = dict(base, items=10, picture_share=0.15, text_chars=900, text_words=150, title_fields=4, drawing_number=True)
    assert DS.decide(DS.Features(**form)) is None  # a title-block form with a logo and almost no lines: no sheet
    assert DS.decide(DS.Features(**dict(form, items=250))) == DS.TITLE_BLOCK  # the same with a drawn picture: a sheet
    assert DS._tags("FIC-101 P-101A V-2001 PG-12 the") == 3  # the tag test's own counting, PG markers never counted


# ------------------------------------------------------------------ S2 / S3: a long document


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "pages.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()
    yield tmp_path
    db.reset_connection()


TEXT = "Invented general requirements for the supply of the equipment of the invented unit, stated in plain words."


def _long(tmp_path, doc_id: str, n_pages: int, sheet_at: int | None) -> None:
    pdf = pymupdf.open()
    texts = []
    for n in range(1, n_pages + 1):
        if n == sheet_at:
            page = pdf.new_page(width=SHEET_W, height=SHEET_H)
            keep = TP._text
            TP._text = lambda *a, **k: None
            try:
                TP.pid(page)
            finally:
                TP._text = keep
            _frame(page)
            texts.append("")
        else:
            pdf.new_page().insert_text((72, 72), TEXT, fontsize=8)
            texts.append(TEXT)
    path = tmp_path / f"{doc_id}.pdf"
    pdf.save(str(path))
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES (?,?,?,1,?,'ready','x',?)", (doc_id, f"{doc_id}.pdf", f"sha-{doc_id}", str(path), n_pages))  # fmt: skip
        for n, t in enumerate(texts, 1):
            conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)", (doc_id, n, t, len(t)))


def test_s2_a_drawing_sheet_deep_inside_a_long_document_is_found_and_only_it_is_read_for_lines(library, monkeypatch):
    _long(library, "long-report", 30, sheet_at=27)
    _sheet(library / "twin.pdf", text=True)
    words = _words_of(library / "twin.pdf")
    asked = []

    def fake_lines(stored_path, sha256, page_no):
        asked.append(page_no)
        return _lines_of(words)

    from app import ocr

    monkeypatch.setattr(ocr, "page_lines", fake_lines)
    monkeypatch.setattr(settings, "pid_ocr_words_enabled", True)
    with db.connect() as conn:
        assert D.looks_like_drawing(conn, "long-report") is False  # the document-level test alone never finds it
        while D.backfill_one(conn):
            pass
        state = D.read_state(conn, "long-report")
        assert (state["state"], state["drawing"], state["tags"]) == ("read", 1, 0)  # no tag in its text layer: none kept
        assert D.sheet_pages(conn, "long-report") == {27: DS.SHEET}
        assert D.pages_to_read(conn, "long-report") == frozenset({27})
        while S.backfill_one(conn):
            pass
        pages = S.current_pages(conn, "long-report")
    assert set(pages) == {27} and asked == [27]  # the 29 text pages are never read for lines, nor recognised
    assert pages[27].state == G.READ and pages[27].words_from == G.OCR
    assert {n.tag for n in pages[27].nodes if n.tag} >= {"P-101", "XV-201", "V-301", "PSV-9401", "PT-101"}


def test_s3_a_long_text_document_is_still_no_drawing_keeps_no_tag_and_holds_no_sheet(library):
    _long(library, "long-spec", 25, sheet_at=None)
    with db.connect() as conn:
        while D.backfill_one(conn):
            pass
        state = D.read_state(conn, "long-spec")
        assert (state["state"], state["drawing"], state["tags"]) == (D.NOT_A_DRAWING, 0, 0)
        assert D.sheet_pages(conn, "long-spec") == {}


# ------------------------------------------------------------------ O1-O3: recognised words into the line reader


def test_o1_recognised_lines_become_word_boxes_in_proportion_to_their_characters():
    out = DS.line_words([("AB CD", (0, 0, 50, 10)), ("X-1", (5, 5, 25, 12)), ("PT 101", (0, 0, 10, 60)), ("  ", (0, 0, 1, 1))])
    assert out[0] == (0.0, 0.0, 20.0, 10.0, "AB") and out[1] == (30.0, 0.0, 50.0, 10.0, "CD")
    assert out[2] == (5.0, 5.0, 25.0, 12.0, "X-1")
    assert out[3][4] == "PT" and out[3][1] == 0.0 and out[3][3] == pytest.approx(20.0) and out[3][0] == 0.0  # upright: top down
    assert out[4][4] == "101" and out[4][1] == pytest.approx(30.0) and len(out) == 5


def _graph_shape(g: G.PageGraph):
    tag = {n.no: n.tag or n.kind for n in g.nodes}
    return ({(n.tag, n.kind) for n in g.nodes if n.tag},
            {(k.kind, frozenset(tag[m] for m in k.members), tuple(k.line_numbers)) for k in g.links})  # fmt: skip


def test_o2_a_sheet_with_its_text_drawn_as_lines_reads_as_its_text_layer_twin_with_recognised_words(tmp_path):
    _sheet(tmp_path / "twin.pdf", text=True)
    _sheet(tmp_path / "lines.pdf", text=False)
    words = _words_of(tmp_path / "twin.pdf")
    _s, twin, _n, _t = S.read_file(tmp_path / "twin.pdf")
    _s, blind, _n, _t = S.read_file(tmp_path / "lines.pdf")
    _s, seen, _n, _t = S.read_file(tmp_path / "lines.pdf", ocr_words=lambda n: DS.line_words(_lines_of(words)))
    assert twin[1].state == G.READ and twin[1].words_from == ""
    assert blind[1].state == G.NOT_PID  # no word on the page: nothing read, never a guess
    assert seen[1].state == G.READ and seen[1].words_from == G.OCR
    assert _graph_shape(seen[1]) == _graph_shape(twin[1])
    assert G.OCR_WORDS in G.summary(seen[1]) and G.OCR_WORDS not in G.summary(twin[1])


def test_o2_the_store_keeps_where_the_words_came_from(library, monkeypatch):
    _sheet(library / "twin.pdf", text=True)
    words = _words_of(library / "twin.pdf")
    _sheet(library / "dwg-lines.pdf", text=False)
    from app import ocr

    monkeypatch.setattr(ocr, "page_lines", lambda *a: _lines_of(words))
    monkeypatch.setattr(settings, "pid_ocr_words_enabled", True)
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('dwg-lines','dwg-lines.pdf','sha-l',1,?,'ready','x',1)", (str(library / "dwg-lines.pdf"),))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('dwg-lines',1,'',0,0)")
        S.read_document(conn, "dwg-lines", drawing=True)
        assert S.current_pages(conn, "dwg-lines")[1].words_from == G.OCR


def test_o3_the_way_back_switch_and_a_review_ask_the_recogniser_nothing(library, monkeypatch):
    _sheet(library / "dwg-lines.pdf", text=False)
    from app import ocr

    asked = []
    monkeypatch.setattr(ocr, "page_lines", lambda *a: asked.append(a) or [])
    monkeypatch.setattr(settings, "pid_ocr_words_enabled", False)
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('dwg-lines','dwg-lines.pdf','sha-l',1,?,'ready','x',1)", (str(library / "dwg-lines.pdf"),))  # fmt: skip
        S.read_document(conn, "dwg-lines", drawing=True)
        assert S.current_pages(conn, "dwg-lines")[1].state == G.NOT_PID
    S.read_file(library / "dwg-lines.pdf", max_pages=S.REVIEW_PAGES)  # the review's own in-memory read
    assert asked == []


def test_s4_a_page_past_the_measuring_cap_is_not_parsed_and_is_said_to_hold_too_many_drawn_items(monkeypatch):
    doc = pymupdf.open()
    page = doc.new_page(width=SHEET_W, height=SHEET_H)
    shape = page.new_shape()
    for i in range(3000):
        shape.draw_line((20 + i % 1000, 20 + i // 10), (25 + i % 1000, 23 + i // 10))
    shape.finish()
    shape.commit()
    page = doc.load_page(0)
    assert DS.measure(page).note == "" and DS.measure(page).items >= 3000
    monkeypatch.setattr(DS, "MAX_MEASURE_BYTES", 10_000)  # an invented low cap: this page is past it
    monkeypatch.setattr(type(page), "get_cdrawings", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("parsed")))
    f = DS.measure(page)
    assert f.note.startswith("too many drawn items: ") and f.items >= 10_000 // DS.ITEM_BYTES
    assert DS.decide(f) == DS.SHEET  # past the cap counts as drawn


def _review_job(conn, state: str) -> None:
    conn.execute("INSERT OR IGNORE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) "
                 "VALUES ('paper-r','paper-r.pdf','sha-r',1,'paper-r.pdf','ready','x')")  # fmt: skip
    conn.execute("INSERT OR REPLACE INTO jobs(id,document_id,stage,state,started_at,updated_at,review_run_id) "
                 "VALUES ('job-r','paper-r','review',?,'t','t','run-r')", (state,))  # fmt: skip
    conn.commit()


def test_o4_while_a_review_job_waits_the_line_reader_parses_and_writes_nothing_and_reads_the_page_after(library, monkeypatch):
    _sheet(library / "twin.pdf", text=True)
    words = _words_of(library / "twin.pdf")
    _sheet(library / "dwg-lines.pdf", text=False)
    from app import ocr

    asked, parsed = [], []
    monkeypatch.setattr(ocr, "page_lines", lambda *a: asked.append(a) or _lines_of(words))
    real_raw = G.raw_page
    monkeypatch.setattr(G, "raw_page", lambda page: parsed.append(1) or real_raw(page))
    monkeypatch.setattr(settings, "pid_ocr_words_enabled", True)
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('dwg-lines','dwg-lines.pdf','sha-l',1,?,'ready','x',1)", (str(library / "dwg-lines.pdf"),))  # fmt: skip
        D.read_document(conn, "dwg-lines")  # its tags read (a named drawing): the line reader's backfill now wants it
        _review_job(conn, "queued")
        before = conn.total_changes
        for _ in range(5):  # five worker passes while the review waits
            assert S.backfill_one(conn) is False  # the worker goes to its idle wait: no loop
        assert parsed == [] and asked == [] and conn.total_changes == before  # nothing parsed, nothing written
        # a review that starts while a read is under way: the read stops before the next page is loaded
        state, pages, nxt, _t = S.read_file(library / "dwg-lines.pdf", paused=lambda: True)
        assert (state, pages, nxt, parsed) == (S.INTERRUPTED, {}, 1, [])
        _review_job(conn, "done")  # the review ended
        assert S.backfill_one(conn) is True
        assert len(asked) == 1 and S.current_pages(conn, "dwg-lines")[1].words_from == G.OCR


def test_o4_the_review_job_check_reads_the_jobs_table(library):
    with db.connect() as conn:
        assert S.review_waiting(conn) is False
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at) "
                     "VALUES ('paper-r','paper-r.pdf','sha-r',1,'paper-r.pdf','ready','x')")  # fmt: skip
        conn.execute("INSERT INTO jobs(id,document_id,stage,state,started_at,updated_at,review_run_id) "
                     "VALUES ('job-r','paper-r','review','queued','t','t','run-r')")  # fmt: skip
        assert S.review_waiting(conn) is True  # a queued review job
        conn.execute("UPDATE jobs SET state = 'running' WHERE id = 'job-r'")
        assert S.review_waiting(conn) is True
        conn.execute("UPDATE jobs SET state = 'done' WHERE id = 'job-r'")
        assert S.review_waiting(conn) is False

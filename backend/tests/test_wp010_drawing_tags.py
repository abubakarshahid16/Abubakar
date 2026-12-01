"""Package 010, milestone 4: tags on a drawing with where they stand (`drawing_tags`). Invented drawings, made here with PyMuPDF.

Measured first (an invented vector P&ID): the app's tag reader found 0 of its 10 tags (it needs a "Tag No." label), the instrument
circle's "FIC" and "101" were two words, and no word position was kept. Acceptance points:
  T1 line numbers (led by their size), instrument tags (one word, a circle's letters above its number, or side by side; the join is
     said) and equipment tags are read with their rectangles; a document number, a revision or a plain number is no tag;
  T2 kept per document and file; a search by tag finds it on the drawings the caller may read only (rule 5), a train's members from
     its base tag, never an older file's reading; a scanned page is counted as not read, never as "no tag";
  T3 the routes answer within access; the page viewer's box comes from the stored rectangles;
  T4 chat's document search gives each place as a source "found on the drawing at ...", read by code (never an AI reading);
  T5 the way-back switch turns it all off.
"""

from __future__ import annotations

import pymupdf
import pytest

from app import chat_tools, classification, db, drawing_tags as D, highlight
from app.access import AccessScope
from app.api import drawing_tags as api
from app.config import settings


def drawing(path, *, title="DRAWING NO. INV-PID-0001  REV B", scanned_page=False) -> list[str]:
    """An invented P&ID-like vector page (and, when asked, a second page with no text layer, as a scan has). Returns the pages' text."""
    doc = pymupdf.open()
    page = doc.new_page(width=1190, height=842)

    def text(x, y, s, size=8, rotate=0):
        page.insert_text((x, y), s, fontsize=size, rotate=rotate)

    text(105, 440, "V-2001")
    text(385, 445, "P-101A")
    text(445, 445, "P-101B")
    text(720, 350, "E-301")
    text(1000, 450, "TK-101")
    for x, y, letters, num in ((300, 200, "FIC", "101"), (520, 200, "PT", "102")):
        page.draw_circle((x, y), 14)
        text(x - 8, y - 3, letters, 7)
        text(x - 8, y + 9, num, 7)
    text(900, 120, "TT")
    text(912, 120, "305")  # side by side on one line
    text(200, 355, '6"-P-1001-A1A')
    text(770, 560, '2"-CW-2003-B1', rotate=90)
    text(950, 780, title, 9)
    text(950, 800, "SCALE 1 TO 100  SHEET 2 OF 4  2024", 9)
    if scanned_page:
        doc.new_page().draw_rect(pymupdf.Rect(50, 50, 200, 200))  # lines only: no text layer
    doc.save(str(path))
    with pymupdf.open(str(path)) as opened:
        return [p.get_text() for p in opened]


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "tags.sqlite")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    db.reset_connection()
    db.init_db()

    def put(doc_id: str, **kw) -> None:
        path = tmp_path / f"{doc_id}.pdf"
        texts = drawing(path, **kw)
        with db.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                         "VALUES (?,?,?,1,?,'ready','x',?)", (doc_id, f"{doc_id}.pdf", f"sha-{doc_id}", str(path), len(texts)))  # fmt: skip
            conn.execute("DELETE FROM pages WHERE document_id = ?", (doc_id,))
            for n, t in enumerate(texts, 1):
                conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES (?,?,?,?,0)", (doc_id, n, t, len(t)))

    yield put
    db.reset_connection()


def test_t1_the_tags_of_a_drawing_are_read_with_where_they_stand(tmp_path):
    texts = drawing(tmp_path / "d.pdf")
    assert classification._tag_hits(1, texts[0]) == []  # measured: the label-led reader finds none on a drawing
    with pymupdf.open(str(tmp_path / "d.pdf")) as doc:
        tags = {t.tag: t for t in D.read_words(doc[0].get_text("words"))}
    assert set(tags) == {"V-2001", "P-101A", "P-101B", "E-301", "TK-101", "FIC-101", "PT-102", "TT-305", '6"-P-1001-A1A',
                         '2"-CW-2003-B1'}  # fmt: skip
    assert tags["FIC-101"].kind == "instrument" and tags["FIC-101"].how == D.JOINED
    assert tags["TT-305"].how == D.SIDE_BY_SIDE
    assert tags["TK-101"].kind == "equipment" and tags["P-101A"].kind == "equipment"
    assert tags['2"-CW-2003-B1'].kind == "line" and tags['6"-P-1001-A1A'].kind == "line"
    x0, y0, x1, y1 = tags["FIC-101"].rect
    assert 285 < x0 < x1 < 310 and 185 < y0 < y1 < 215  # inside its circle (centre 300, 200; radius 14)
    assert all(t.how == D.FROM_TEXT for name, t in tags.items() if name not in ("FIC-101", "PT-102", "TT-305"))


def test_t2_a_search_looks_up_stored_tags_only_on_readable_drawings_and_never_an_old_files_reading(library):
    library("dwg-a", scanned_page=True)
    library("dwg-hidden")
    with db.connect() as conn:
        before = D.find(conn, "fic 101", frozenset({"dwg-a"}))
        assert before["hits"] == [] and before["not_read_yet"] == 1  # nothing is read by a search: the drawing is counted
        assert D.read_state(conn, "dwg-a") is None
        D.read_document(conn, "dwg-a")  # read on request (or at ingestion)
        found = D.find(conn, "fic 101", frozenset({"dwg-a"}))
        assert [(h["document_id"], h["page_no"], h["tag"]) for h in found["hits"]] == [("dwg-a", 1, "FIC-101")]
        assert found["not_read_yet"] == 0
        train = D.find(conn, "P-101", frozenset({"dwg-a"}))
        assert sorted(h["tag"] for h in train["hits"]) == ["P-101A", "P-101B"]  # a train's members from its base tag
        assert D.find(conn, "P-10", frozenset({"dwg-a"}))["hits"] == []  # a shorter number is another tag, never a prefix match
        assert D.find(conn, "FIC-101", frozenset({"dwg-hidden"}))["hits"] == []  # read access narrows (and nothing is read)
        state = D.read_state(conn, "dwg-a")
        assert state["pages_read"] == 1 and state["pages_no_text"] == 1  # the scanned page: not read here, never "no tag"
        conn.execute("UPDATE documents SET sha256='sha-new' WHERE id='dwg-a'")  # a new file of the document
        conn.commit()
        assert D.tags_of(conn, "dwg-a") == []  # the old file's reading is never served
        again = D.find(conn, "FIC-101", frozenset({"dwg-a"}))
        assert again["hits"] == [] and again["not_read_yet"] == 1  # counted again until it is read again


def test_t2_tags_are_read_at_ingestion_for_drawings_only(library, tmp_path):
    library("dwg-a")
    path = tmp_path / "spec-b.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "The pump P-101A shall be supplied with a seal to the general specification. " * 3, fontsize=8)
    doc.save(str(path))
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('spec-b','spec-b.pdf','sha-spec-b',1,?,'ready','x',1)", (str(path),))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('spec-b',1,?,10,0)",
                     ("The pump P-101A shall be supplied with a seal to the general specification. " * 3,))  # fmt: skip
    D.on_indexed("dwg-a")
    D.on_indexed("spec-b")
    with db.connect() as conn:
        assert D.read_state(conn, "dwg-a")["tags"] == 10
        assert D.read_state(conn, "spec-b") is None  # no drawing: not read at ingestion
        D.read_document(conn, "spec-b")  # on request only
        hit = D.find(conn, "P-101A", frozenset({"spec-b"}))["hits"][0]
    assert D.where_words(hit).startswith("found on page 1 at x ")  # no drawing: never "found on the drawing"


def test_t1_standards_materials_ratings_sensors_and_header_words_are_never_tags():
    shaped = ["API-610", "SS316", "A105", "PN16", "DN50", "CL150", "IS-2062", "DWG-001", "SH-02", "QTY-10", "PT100", "PT-100",
              "REV01", "B31", "ASME-B16", "NACE-0175", "SAES-W-010"]  # fmt: skip
    assert [w for w in shaped if D.kind_of(w)] == []
    words = [(10 + 60 * n, 10, 50 + 60 * n, 20, w) for n, w in enumerate(shaped)]
    words += [(10, 100, 30, 110, "QTY"), (10, 112, 24, 122, "10"), (60, 100, 72, 110, "SH"), (60, 112, 72, 122, "02"),
              (110, 100, 122, 110, "PT"), (110, 112, 128, 122, "100")]  # header words and a sensor type above numbers
    assert D.read_words(words) == []


def test_t3_the_routes_answer_within_access_and_the_box_comes_from_the_stored_rectangle(library, monkeypatch):
    from fastapi import HTTPException

    library("dwg-a")
    library("dwg-hidden")
    scope = AccessScope("u1", frozenset({"dwg-a"}), capabilities=frozenset())
    assert api.search_tags("FIC-101", scope)["not_read_words"] == "1 drawing(s) not read for tags yet"
    listing = api.read_document_tags("dwg-a", scope)
    assert listing["state"] == "read" and len(listing["tags"]) == 10
    out = api.search_tags("FIC-101", scope)
    assert [h["document_id"] for h in out["hits"]] == ["dwg-a"]
    assert out["hits"][0]["where"].startswith("found on the drawing at x ") and "joined by code" in out["hits"][0]["where"]
    assert out["hits"][0]["kind_words"] == "looks like an instrument tag"  # the kind is a guess, said as one
    assert api.document_tags("dwg-a", scope)["tags"] == listing["tags"]  # the GET lists what was kept, reads nothing new
    with pytest.raises(HTTPException):
        api.document_tags("dwg-hidden", scope)
    with pytest.raises(HTTPException):
        api.read_document_tags("dwg-hidden", scope)
    box = highlight.for_chunk("dwg-a", f"{highlight.TAG_CHUNK}1:FIC-101", "where is FIC-101")
    assert box["located"] and len(box["rects"]) == 1
    assert not highlight.for_chunk("dwg-a", f"{highlight.TAG_CHUNK}1:FIC-999", "q")["located"]
    monkeypatch.setattr(settings, "drawing_tags_enabled", False)
    with pytest.raises(HTTPException) as off:
        api.search_tags("FIC-101", scope)
    assert off.value.status_code == 404


def test_t4_chats_document_search_gives_each_stored_place_read_by_code_and_never_a_code_word(library, monkeypatch):
    library("dwg-a")
    monkeypatch.setattr(chat_tools.search_mod, "search", lambda *a, **k: {"hits": []})
    assert not chat_tools.run_search_documents({"query": "where is FIC-101?"}, allowed_document_ids=frozenset({"dwg-a"})).sources_added
    with db.connect() as conn:
        D.read_document(conn, "dwg-a")
    run = chat_tools.run_search_documents({"query": "where is FIC-101 shown?"}, allowed_document_ids=frozenset({"dwg-a"}))
    place = next(s for s in run.sources_added if s["chunk_id"].startswith(highlight.TAG_CHUNK))
    assert place["text"].startswith("FIC-101 (looks like an instrument tag) found on the drawing at x ")
    assert "AI" not in place["text"] and place["section"] == "tag on the drawing" and place["highlight"] == [0, 7]
    codes = chat_tools.run_search_documents({"query": "what does SAES-W-010 say about API-610 and PN16 for E-301"},
                                            allowed_document_ids=frozenset({"dwg-a"}))  # fmt: skip
    assert [s["text"].split(" ")[0] for s in codes.sources_added] == ["E-301"]  # never W-010, API-610 or PN16
    none = chat_tools.run_search_documents({"query": "where is FIC-101 shown?"}, allowed_document_ids=frozenset())
    assert not none.sources_added


def test_t5_the_way_back_switch_turns_it_off(library, monkeypatch):
    library("dwg-a")
    monkeypatch.setattr(settings, "drawing_tags_enabled", False)
    with db.connect() as conn:
        assert D.find(conn, "FIC-101", frozenset({"dwg-a"}))["hits"] == []
    assert chat_tools.drawing_tag_sources("FIC-101", frozenset({"dwg-a"})) == []


def test_t1_words_of_a_sentence_or_a_table_row_are_never_joined():
    words = [  # "SCALE 1 TO 100" on one line; a table: header "PT  TT" above "102  305"
        (10, 10, 40, 20, "SCALE"), (44, 10, 50, 20, "1"), (54, 10, 66, 20, "TO"), (70, 10, 88, 20, "100"),
        (10, 40, 22, 50, "PT"), (30, 40, 42, 50, "TT"), (10, 52, 28, 62, "102"), (30, 52, 48, 62, "305"),
    ]  # fmt: skip
    assert D.read_words(words) == []


# ------------------------------------------------------------------ the idle-time backfill (next increment)


def test_b1_the_idle_backfill_reads_held_drawings_one_at_a_time_and_records_the_rest(library, tmp_path):
    library("dwg-a")
    path = tmp_path / "spec-b.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "General requirements for coating.", fontsize=8)
    doc.save(str(path))
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('spec-b','spec-b.pdf','sha-spec-b',1,?,'ready','y',1)", (str(path),))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('spec-b',1,'General requirements.',10,0)")
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('note-c','note-c.docx','sha-c',1,'note-c.docx','ready','z',1)")  # no PDF: never looked at
        assert D.backfill_progress(conn)["pending"] == 2
        assert D.backfill_one(conn) is True and D.read_state(conn, "dwg-a")["tags"] == 10  # one step: one document
        assert D.backfill_progress(conn)["pending"] == 1
        assert D.backfill_one(conn) is True and D.read_state(conn, "spec-b")["state"] == D.NOT_A_DRAWING
        assert D.backfill_one(conn) is False  # nothing left: the spec is not looked at again
        assert D.backfill_progress(conn) == {"looked_at": 2, "drawings_read": 1, "tags": 10, "pending": 0}
        conn.execute("UPDATE documents SET sha256='sha-spec-new' WHERE id='spec-b'")  # a new file: looked at again
        conn.commit()
        assert D.backfill_progress(conn)["pending"] == 1


def test_b2_the_worker_reads_tags_only_when_no_document_waits_and_one_step_at_a_time(monkeypatch):
    from app import drawing_tags, ingest

    worker = ingest.IngestionWorker(poll_seconds=0.01)
    order: list[str] = []
    queue = ["doc-1"]
    monkeypatch.setattr(worker, "_next_document", lambda: queue.pop(0) if queue else None)
    monkeypatch.setattr(worker, "process", lambda doc: order.append(f"process {doc}"))
    monkeypatch.setattr(worker, "_is_finished", lambda doc: True)
    monkeypatch.setattr(worker, "_release", lambda doc: None)
    monkeypatch.setattr(worker, "_drain_standard_extraction", lambda: False)
    steps = iter([True, True, False])

    def step():
        order.append("tags")
        if len(order) == 3:
            queue.append("doc-2")  # real work arrives between two steps of the backfill
        more = next(steps, False)
        if not more:
            worker._stop.set()
        return more

    monkeypatch.setattr(drawing_tags, "backfill_one", step)
    worker._upload_run()
    assert order == ["process doc-1", "tags", "tags", "process doc-2", "tags"]


def test_b3_the_progress_route_is_for_an_administrator_and_counts_only(library):
    from fastapi import HTTPException

    library("dwg-a")
    with pytest.raises(HTTPException) as nope:
        api.backfill_progress(AccessScope("u1", frozenset({"dwg-a"}), capabilities=frozenset()))
    assert nope.value.status_code == 403
    admin = AccessScope("u1", frozenset({"dwg-a"}), capabilities=frozenset({"admin"}))
    assert api.backfill_progress(admin) == {"looked_at": 0, "drawings_read": 0, "tags": 0, "pending": 1}


def test_c1_a_pressure_gauge_tag_is_read(tmp_path):
    """Review A of c2645522: PG is the pressure-gauge code, never a page header to leave out."""
    assert D.kind_of("PG-101") == "instrument"
    words = [(10, 10, 22, 20, "PG"), (10, 22, 28, 32, "101")]  # a PG circle over its number
    assert [(t.tag, t.kind) for t in D.read_words(words)] == [("PG-101", "instrument")]


def test_c2_a_tag_on_a_document_that_is_no_drawing_is_said_to_be_on_its_page(library, tmp_path, monkeypatch):
    path = tmp_path / "spec-b.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "The pump P-101A shall have a seal.", fontsize=8)
    doc.save(str(path))
    with db.connect() as conn:
        conn.execute("INSERT INTO documents(id,filename,sha256,size_bytes,stored_path,status,uploaded_at,page_count) "
                     "VALUES ('spec-b','spec-b.pdf','sha-spec-b',1,?,'ready','x',1)", (str(path),))  # fmt: skip
        conn.execute("INSERT INTO pages(document_id,page_no,text,char_count,batch_no) VALUES ('spec-b',1,'The pump P-101A shall have a seal.',10,0)")
        D.read_document(conn, "spec-b")
    monkeypatch.setattr(chat_tools.search_mod, "search", lambda *a, **k: {"hits": []})
    run = chat_tools.run_search_documents({"query": "seal of P-101A"}, allowed_document_ids=frozenset({"spec-b"}))
    place = next(s for s in run.sources_added if s["chunk_id"].startswith(highlight.TAG_CHUNK))
    assert place["section"] == "tag on page 1" and "found on page 1 at" in place["text"]
